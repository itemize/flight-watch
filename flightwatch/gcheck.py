"""집 PC 에서 구글 항공권 가격을 확인해 저장소에 올린다.

Google 은 GitHub Actions 같은 서버에서 온 조회를 거절해서, 구글 가격은 일반 인터넷 회선의 PC 에서만 읽을 수 있다.
그래서 PC 가 (작업 스케줄러 등으로) 이 모듈을 돌려 가격을 state/google_deals.json 에 올려 두면,
1시간마다 도는 Actions 검색(main.py)이 그 가격을 목록과 알림에 쓴다.

  python -m flightwatch.gcheck              # 확인 + 저장소에 올리기 (git pull → 확인 → commit → push)
  python -m flightwatch.gcheck --no-push    # 확인만 하고 파일만 고침
  python -m flightwatch.gcheck --limit 5 --no-push
  python -m flightwatch.gcheck --method fast-flights --limit 200 --minutes 40   # Chrome 없이 전체 후보를 한 번에

- 무엇을 확인할지: Actions 검색이 Kiwi.com 으로 추린 후보(state/candidates.json) 중 확인한 지 오래된 것부터
- 기록: state/google.json (언제 물어봤는지), state/google_deals.json (받은 왕복 조합). 이 두 파일은 PC 만 고친다
"""

import argparse
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import aviaseek, google, schedule
from .dates import weekend_trips
from .match import RoundTrip

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
PROBE = 3  # 연달아 이만큼 실패하면 막힌 것으로 보고 그만둠
KEEP = 3   # 조합마다 남겨 둘 왕복 조합 수 (싼 순)


def try_google(jobs, pax, delay, deadline, limit: int = 20, cap: int | None = None, max_dur: int | None = None,
               workers: int = 1) -> tuple[dict, str]:
    """구글 항공권 왕복 검색. 연달아 PROBE 번 실패하면 막힌 것으로 보고 그만둔다.

    cap(예산)을 넘는 가는 편은 오는 편을 받아 오지 않는다 (그 조합은 빈 목록).
    workers 가 2 이상이면 fast-flights 조회를 그만큼 동시에 보낸다 (3개까지는 거절이 늘지 않았다).
    Chrome 은 한 번에 하나만 쓸 수 있어서, auto 방식이면 fast-flights 로 못 찾은 조합만 그 뒤에 차례로 다시 묻는다.
    """
    results, lock = {}, threading.Lock()
    st = {"error": "", "streak": 0, "stop": False}
    ok_out = (lambda leg: leg.duration <= max_dur) if max_dur else None

    def ask(job, how=None) -> bool:
        """한 건 조회해 results 에 넣는다. 조합을 찾았으면 True."""
        o, d, t = job
        with lock:
            if st["stop"] or st["streak"] >= PROBE or time.time() > deadline:
                return False
        try:
            dep, ret = t.depart.isoformat(), t.ret.isoformat()
            combos = google.search_round_trip(o, d, dep, ret, pax, cap=cap, ok_out=ok_out, delay=delay, how=how)
            url = google.round_trip_url(o, d, dep, ret, pax)
            with lock:
                # 왕복 운임이라 편도별 가격은 없다 (0 이면 화면에서 숨김)
                results[job] = [RoundTrip(replace(a, price=0), replace(b, price=0), total, source="google", url=url)
                                for a, b, total in combos]
                st["streak"] = 0
            return bool(combos)
        except google.EmptyResult as e:
            with lock:  # 항공편(또는 3인 좌석)이 없는 날. 조회 자체는 된 것이라 막힌 것으로 세지 않는다
                results.setdefault(job, [])
                st["error"], st["streak"] = str(e), 0
        except google.Blocked as e:
            with lock:  # 접속 위치 때문에 막힌 것이라 더 물어도 같다
                st["error"], st["stop"] = str(e), True
        except Exception as e:
            with lock:
                st["error"], st["streak"] = str(e), st["streak"] + 1
        return False

    jobs = jobs[:limit]
    try:
        ways = google._ways()
        if workers > 1 and ways[0] == "fast-flights":
            with ThreadPoolExecutor(workers) as pool:
                found = list(pool.map(lambda job: ask(job, "fast-flights"), jobs))
            if "browser" in ways:
                st["streak"] = 0
                for job, ok in zip(jobs, found):
                    if not ok:
                        ask(job, "browser")
        else:
            for job in jobs:
                ask(job)
    finally:
        google.close()
    return results, st["error"]


def to_dict(r: RoundTrip) -> dict:
    return {"total": r.total, "url": r.url, "out": asdict(r.out), "back": asdict(r.back)}


def from_dict(d: dict, at: str = "") -> RoundTrip:
    return RoundTrip(google.Leg(**d["out"]), google.Leg(**d["back"]), d["total"], source="google", url=d["url"], at=at)


def fresh(store: dict, now: datetime, hours: float) -> dict[str, list[RoundTrip]]:
    """hours 시간 안에 확인한 조합만 {키: 왕복 조합 목록}. 형식이 어긋난 기록은 건너뛴다."""
    out = {}
    for k, e in store.items():
        try:
            if now - datetime.fromisoformat(e["at"]) <= timedelta(hours=hours):
                out[k] = [from_dict(d, e["at"]) for d in e["options"]]
        except (KeyError, TypeError, ValueError):
            continue
    return out


def git(*args: str) -> bool:
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        print(f"git {' '.join(args)} 실패: {(r.stderr or r.stdout).strip()[:300]}", flush=True)
    return r.returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--state-dir", default=str(ROOT / "state"))
    ap.add_argument("--limit", type=int, help="확인할 왕복 건수 (기본: config 의 google.max_per_run)")
    ap.add_argument("--method", choices=google.METHODS, help="구글을 읽는 방법 (기본: config 의 google.method)")
    ap.add_argument("--workers", type=int, help="fast-flights 조회를 동시에 몇 개 보낼지 (기본: config 의 google.workers)")
    ap.add_argument("--minutes", type=float, help="최대 시간(분) (기본: config 의 google.time_budget_min)")
    ap.add_argument("--no-push", action="store_true", help="저장소에 올리지 않음 (git 을 건드리지 않음)")
    args = ap.parse_args()
    push = not args.no_push
    if push and not git("pull", "--rebase", "--autostash", "-q"):
        return 1

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    gc = cfg.get("google") or {}
    google.configure(args.method or gc.get("method", "auto"))
    now = datetime.now(KST)
    end = cfg["end_date"] if isinstance(cfg["end_date"], date) else date.fromisoformat(str(cfg["end_date"]))
    budget, pax = int(cfg["budget_krw"]), cfg["passengers"]
    jobs = {schedule.key(o, d, t.depart, t.ret): (o, d, t)
            for t in weekend_trips(now.date(), end, cfg["trips"])
            for o, oc in cfg["origins"].items() for d in oc["destinations"]}
    state = Path(args.state_dir)
    prices = {k: v for k, v in schedule.load(state / "candidates.json").items() if k in jobs}
    if not prices:
        print("후보 없음 (state/candidates.json 은 Actions 검색이 만든다)", flush=True)
        return 0
    asked = {k: v for k, v in schedule.load(state / "google.json").items() if k in jobs}
    store = {k: v for k, v in schedule.load(state / "google_deals.json").items() if k in jobs}
    keys = aviaseek.pick(prices, asked, args.limit or int(gc.get("max_per_run", 30)))
    t0 = time.time()
    results, error = try_google([jobs[k] for k in keys], pax, float(cfg.get("request_delay_sec", 1.0)),
                                t0 + float(args.minutes or gc.get("time_budget_min", 12)) * 60, limit=len(keys),
                                cap=budget, max_dur=int(cfg["max_duration_minutes"]),
                                workers=args.workers or int(gc.get("workers", 3)))
    stamp = now.isoformat(timespec="minutes")
    for (o, d, t), options in results.items():
        k = schedule.key(o, d, t.depart, t.ret)
        asked[k] = stamp
        store[k] = {"at": stamp, "options": [to_dict(r) for r in sorted(options, key=lambda r: r.total)[:KEEP]]}
    found = sum(1 for o in results.values() if o)
    print(f"구글 {len(results)}/{len(keys)}건 확인 ({time.time() - t0:.0f}초) | 예산 안 {found}건"
          + (f" | 마지막 오류: {error[:200]}" if error else ""), flush=True)
    if not results:
        return 1
    schedule.save(state / "google.json", asked)
    schedule.save(state / "google_deals.json", store)
    if push:
        git("add", "state/google.json", "state/google_deals.json")
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode:
            if not (git("commit", "-q", "-m", "구글 가격 갱신") and git("pull", "--rebase", "--autostash", "-q") and git("push", "-q")):
                return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
