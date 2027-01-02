"""네이버 항공권 왕복 가격 (baenggipyo CLI 로 조회).

네이버 항공권에는 공개 API 가 없다. baenggipyo(https://github.com/Rukkakka/baenggipyo)가 Chromium 으로 네이버 항공권
첫 화면을 열고 그 안에서 조회를 보내므로, 여기서는 그 CLI 를 돌려 JSON 만 읽는다 (조회 한 번에 15~20초).
baenggipyo 는 requirements-naver.txt 로 따로 깔고, 없으면 네이버 확인만 건너뛴다.

- 검색 한 번에 그 날짜의 직항 왕복 조합이 가격순으로 50건까지 온다. 성인·소아를 합친 총액이라 그대로 쓴다.
- 판매처가 비어 있는 가격은 항공사 광고 칸의 가격이라 실시간 가격이 아니다 (살 수 있는지 알 수 없음).
  그런 조합이 조건에 맞는 최저가로 뽑히면 상세 조회로 실시간 최저가를 받아 바꾸고, 확인하지 못한 가격은 쓰지 않는다.

  python -m flightwatch.naver --limit 5                       # 후보 몇 건을 네이버에만 물어 화면에 출력 (저장 안 함)
  python -m flightwatch.naver --key ICN-KIX-2027-02-19-2027-02-21
"""

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .google import Leg
from .match import RoundTrip

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
LIMIT = 50     # 검색 한 번에 받을 조합 수 (baenggipyo 0.9.0 의 상한)
TIMEOUT = 150  # 조회 한 번의 시간 상한 (초)
CONFIRM = 2    # 조합마다 광고 가격을 상세 조회로 확인할 횟수
RETRY_WAIT = 5  # 실패한 조회를 다시 묻기 전에 쉬는 시간 (초)


class NaverError(Exception):
    pass


@dataclass(frozen=True)
class Found:
    """검색 결과의 왕복 조합 하나."""
    trip: RoundTrip
    id: str     # 상세 조회에 쓰는 값
    firm: bool  # 판매처가 있는 실시간 가격인지 (아니면 광고 칸의 가격)


def available() -> bool:
    return importlib.util.find_spec("baenggipyo") is not None


def run(*args: str) -> dict:
    """baenggipyo CLI 를 돌려 JSON 을 읽는다."""
    env = dict(os.environ, PYTHONUTF8="1", BAENGGIPYO_PLAIN="1")
    try:
        r = subprocess.run([sys.executable, "-m", "baenggipyo", *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=TIMEOUT, env=env)
    except subprocess.TimeoutExpired:
        raise NaverError(f"{TIMEOUT}초 안에 답이 없음")
    if r.returncode:
        raise NaverError(" ".join((r.stderr or r.stdout).split())[:300] or f"종료 코드 {r.returncode}")
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise NaverError(f"JSON 이 아닌 답: {r.stdout[:200]!r}")


def search(origin: str, dest: str, depart: str, ret: str, pax: dict) -> dict:
    args = ["naver", "search", "flights", origin, dest, "--depart", depart, "--return", ret,
            "--adults", str(pax.get("adults", 1)), "--direct", "--sort", "합계", "--limit", str(LIMIT)]
    for name in ("children", "infants"):
        if pax.get(name):
            args += [f"--{name}", str(pax[name])]
    return run(*args)


def offers(item_id: str) -> dict:
    return run("naver", "flight", item_id, "--limit", "20")


def _leg(j: dict) -> Leg:
    seg, = j["segments"]  # 직항이면 구간이 하나
    if j["stops"]:
        raise ValueError("경유")
    dep, arr = j["departure_at"], j["arrival_at"]
    return Leg(j["departure_airport"], j["arrival_airport"], dep[:10], dep[11:16], arr[11:16],
               int(j["duration_minutes"]), seg["airline"], seg["flight_number"], 0)


def parse(data: dict, origin: str, dest: str) -> list[Found]:
    """검색 답에서 직항 왕복 조합만. 형식이 어긋난 항목은 건너뛴다."""
    url = (data.get("search") or {}).get("url", "")
    found = []
    for it in data.get("itineraries") or []:
        try:
            out, back = map(_leg, it["journeys"])
            total = it["total_price_krw"]
            if not total or (out.origin, out.dest, back.origin, back.dest) != (origin, dest, dest, origin):
                continue
            found.append(Found(RoundTrip(out, back, int(total), source="naver", url=url), it["id"],
                               bool(it.get("cheapest_seller"))))
        except (KeyError, ValueError, TypeError):
            continue
    return found


def firm_price(data: dict) -> int | None:
    """상세 답에서 광고가 아닌 판매처의 최저가 (없으면 None)."""
    prices = [o["total_price_krw"] for o in data.get("offers") or []
              if isinstance(o, dict) and not o.get("ad") and o.get("total_price_krw")]
    return int(min(prices)) if prices else None


def settle(found: list[Found], choose, detail=offers, tries: int = CONFIRM) -> list[RoundTrip]:
    """실시간 가격인 조합만 돌려준다. choose(조합 목록) 가 고른 것이 광고 가격이면 상세 조회로 실시간 최저가를 받아 바꾼다."""
    for _ in range(tries):
        best = choose([f.trip for f in found])
        hit = best and next((f for f in found if not f.firm and (f.trip.out, f.trip.back, f.trip.total)
                             == (best.out, best.back, best.total)), None)
        if not hit:
            break
        try:
            price = firm_price(detail(hit.id))
        except NaverError:
            price = None
        found = [f for f in found if f is not hit]
        if price:
            found.append(Found(replace(hit.trip, total=price), hit.id, True))
    return [f.trip for f in found if f.firm]


def check(keys: list[str], jobs: dict, pax: dict, deadline: float, choose, ask=search, detail=offers,
          max_fail: int = 3, failed: list | None = None, report=None, wait: float = RETRY_WAIT,
          progress=None) -> tuple[dict, str]:
    """{키: [RoundTrip]} 와 마지막 오류. 연달아 max_fail 번 실패하면 그만둔다.

    네이버가 가끔 500 오류를 내고 바로 다시 물으면 답하므로, 실패한 조회는 wait 초 뒤에 한 번 더 묻는다.

    choose((출발, 도착, 일정), 조합 목록) 은 조건에 맞는 최저가 조합(없으면 None)을 돌려준다. 광고 가격을 확인할 때 쓴다.
    failed 를 주면 조회에 실패한 키를 담는다 (부르는 쪽이 물어본 것으로 적어 뒤로 보낸다).
    report(글) 는 조합마다, progress(글) 는 10% 마다 진행 상황을 알린다.
    """
    results, error, streak = {}, "", 0
    start, step, hits, fails = time.time(), max(1, len(keys) // 10), 0, 0
    for n, k in enumerate(keys, 1):
        if streak >= max_fail or time.time() > deadline:
            break
        o, d, t = jobs[k]
        t0 = time.time()
        try:
            try:
                data = ask(o, d, t.depart.isoformat(), t.ret.isoformat(), pax)
            except NaverError:
                time.sleep(wait)
                data = ask(o, d, t.depart.isoformat(), t.ret.isoformat(), pax)
            found = parse(data, o, d)
            results[k] = settle(found, lambda options: choose(jobs[k], options), detail)
            streak, hits = 0, hits + bool(choose(jobs[k], results[k]))
            if report:
                report(f"네이버 {k}: 조합 {len(found)}건 ({time.time() - t0:.0f}초)")
        except NaverError as e:
            error, streak, fails = str(e), streak + 1, fails + 1
            if failed is not None:
                failed.append(k)
            if report:
                report(f"네이버 {k}: 실패 — {error[:200]}")
        if progress and (n % step == 0 or n == len(keys)):
            progress(f"네이버 확인 {n}/{len(keys)}건 ({100 * n // len(keys)}%) | 예산 안 {hits}건 | 실패 {fails}건 | "
                     f"{time.time() - start:.0f}초")
    return results, error


def main() -> int:
    import yaml

    from . import aviaseek, schedule, site
    from .dates import weekend_trips
    from .match import best_round_trip

    ap = argparse.ArgumentParser(description="후보 몇 건을 네이버에만 물어 화면에 보여준다. 아무것도 저장하지 않는다.")
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--state-dir", default=str(ROOT / "state"))
    ap.add_argument("--limit", type=int, default=5, help="확인할 왕복 건수")
    ap.add_argument("--key", action="append", help="확인할 조합 (출발-도착-가는날-오는날, 반복 가능). 없으면 후보에서 고른다")
    ap.add_argument("--minutes", type=float, default=15, help="최대 시간(분)")
    args = ap.parse_args()
    if not available():
        print("baenggipyo 가 없음: pip install -r requirements-naver.txt", flush=True)
        return 1

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    now = datetime.now(KST)
    end = cfg["end_date"] if isinstance(cfg["end_date"], date) else date.fromisoformat(str(cfg["end_date"]))
    pax, airports = cfg["passengers"], cfg["airports"]
    jobs = {schedule.key(o, d, t.depart, t.ret): (o, d, t)
            for t in weekend_trips(now.date(), end, cfg["trips"])
            for o, oc in cfg["origins"].items() for d in oc["destinations"]}
    state = Path(args.state_dir)
    if args.key:
        keys = [k for k in args.key if k in jobs]
    else:
        prices = {k: v for k, v in schedule.load(state / "candidates.json").items() if k in jobs}
        keys = aviaseek.pick(prices, schedule.load(state / "naver.json"), args.limit)
    if not keys:
        print("확인할 조합 없음 (state/candidates.json 은 Actions 검색이 만든다)", flush=True)
        return 1

    def choose(job, options):
        o, d, t = job
        return best_round_trip(t, o, d, options, int(cfg["budget_krw"]), int(cfg.get("max_duration_minutes", 0)),
                               japan=bool(airports.get(d, {}).get("japan")),
                               same_airline=bool(cfg.get("same_airline", False)),
                               min_stay=float(cfg.get("min_stay_hours", 0)))

    t0 = time.time()
    results, error = check(keys, jobs, pax, t0 + args.minutes * 60, choose, report=lambda s: print(s, flush=True))
    listed = {site.deal_id(d): d for d in site.load_deals()}
    hits = 0
    for k, options in results.items():
        best, old = choose(jobs[k], options), listed.get(k)
        now_listed = f"{old['total']:,}원 ({old.get('source')})" if old else "없음"
        if best:
            hits += 1
            print(f"  {k}: 네이버 {best.total:,}원 {best.out.flight_no} {best.out.dep_time} / {best.back.flight_no} "
                  f"{best.back.dep_time} | 지금 목록: {now_listed}", flush=True)
        else:
            print(f"  {k}: 조건에 맞는 조합 없음 (실시간 가격 {len(options)}건) | 지금 목록: {now_listed}", flush=True)
    print(f"네이버 {len(results)}/{len(keys)}건 성공 ({time.time() - t0:.0f}초) | 예산 안 {hits}건"
          + (f" | 마지막 오류: {error[:300]}" if error else ""), flush=True)
    return 0 if len(results) * 2 >= len(keys) else 1  # 절반 넘게 실패하면 실패로 표시


if __name__ == "__main__":
    sys.exit(main())
