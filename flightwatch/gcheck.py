"""집 PC 에서 구글 항공권 가격을 확인해 저장소에 올린다.

Google 은 GitHub Actions 같은 서버에서 온 조회를 거절해서, 구글 가격은 일반 인터넷 회선의 PC 에서만 읽을 수 있다.
그래서 PC 가 (작업 스케줄러 등으로) 이 모듈을 돌려 가격을 state/google_deals.json 에 올린다.
웹페이지 목록(docs/data/deals.json)에는 이때 바로 넣어 올리고, 텔레그램 알림은 1시간마다 도는 Actions 검색(main.py)이
그 가격을 다시 읽으면서 보낸다.

  python -m flightwatch.gcheck              # 확인 + 저장소(main)에 올리기
  python -m flightwatch.gcheck --no-push    # 확인만 하고 이 폴더의 파일만 고침
  python -m flightwatch.gcheck --limit 5 --no-push
  python -m flightwatch.gcheck --method fast-flights --limit 200 --minutes 40   # Chrome 없이 전체 후보를 한 번에
  python -m flightwatch.gcheck --all --method fast-flights --minutes 40         # 후보가 아닌 조합까지 전부 (전수조사)
  python -m flightwatch.gcheck --all --origin CJJ --method fast-flights         # 청주 출발만 전부

- 무엇을 확인할지: Actions 검색이 Kiwi.com 으로 추린 후보(state/candidates.json) 중 확인한 지 오래된 것부터
- 기록: state/google.json (언제 물어봤는지, 실패 포함), state/google_deals.json (받은 왕복 조합). 이 두 파일은 PC 만 고친다
- docs/data/deals.json 은 Actions 검색도 고친다. 그쪽이 먼저 올렸으면 받아서 다시 넣고, 겹치면 Actions 쪽 목록이 남는다
  (그때 빠진 구글 가격은 다음 Actions 검색이 state/google_deals.json 에서 다시 넣는다)
- 올릴 때는 이 폴더가 아니라 origin/main 을 따로 풀어 둔 사본(main_copy)에서 읽고 고치고 커밋한다.
  이 폴더에서 어느 브랜치로 무엇을 하고 있든 건드리지 않고, 푸시 안 한 커밋이 main 에 딸려 올라가지도 않는다
"""

import argparse
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import aviaseek, google, schedule, site
from .dates import weekend_trips
from .match import RoundTrip, best_round_trip, departed

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
PROBE = 3  # 연달아 이만큼 실패하면 막힌 것으로 보고 그만둠
KEEP = 3   # 조합마다 남겨 둘 왕복 조합 수 (싼 순)
BRANCH = "main"  # Actions 검색과 웹페이지가 읽는 브랜치. 이 폴더가 어느 브랜치든 여기서 받고 여기에 올린다
FILES = ["state/google.json", "state/google_deals.json", "docs/data/deals.json"]  # PC 가 고쳐 올리는 파일


def try_google(jobs, pax, delay, deadline, limit: int = 20, cap: int | None = None, max_dur: int | None = None,
               workers: int = 1, report=None, full: set | None = None, failed: set | None = None) -> tuple[dict, str]:
    """구글 항공권 왕복 검색. 연달아 PROBE 번 실패하면 막힌 것으로 보고 그만둔다.

    cap(예산)을 넘는 가는 편은 오는 편을 받아 오지 않는다 (그 조합은 빈 목록).
    workers 가 2 이상이면 fast-flights 조회를 그만큼 동시에 보낸다 (3개까지는 거절이 늘지 않았다).
    Chrome 은 한 번에 하나만 쓸 수 있어서, auto 방식이면 fast-flights 로 못 찾은 조합만 그 뒤에 차례로 다시 묻는다.
    report(글) 를 주면 10% 마다 진행 상황을 알린다.
    full 을 주면 Chrome 으로 끝까지 확인한 조합을 담는다. fast-flights 는 일부 항공편만 보므로 거기서 못 찾은 것은
    없다는 뜻이 아니지만, Chrome 이 답한 것은 그 조합의 전부라 이전 구글 가격을 지워도 된다.
    failed 를 주면 거절·오류로 답을 못 받은 조합을 담는다 (접속 위치 때문에 막힌 것은 그 조합 탓이 아니라 담지 않는다).
    """
    results, lock = {}, threading.Lock()
    st = {"error": "", "streak": 0, "stop": False}
    ok_out = (lambda leg: leg.duration <= max_dur) if max_dur else None
    ways = google._ways()

    def note(box, job, on=True):
        if box is not None:
            box.add(job) if on else box.discard(job)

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
                # Leg.price 는 구글이 준 왕복 총액이지 편도 가격이 아니라서 남기지 않는다
                results[job] = [RoundTrip(replace(a, price=0), replace(b, price=0), total, source="google", url=url)
                                for a, b, total in combos]
                st["streak"] = 0
                # 방법을 정해 물었으면 그 방법이, 아니면(차례로 써 봄) 못 찾았을 때만 마지막 방법이 답한 것
                note(full, job, (how or (ways[-1] if not combos or len(ways) == 1 else "")) == "browser")
                note(failed, job, False)
            return bool(combos)
        except google.EmptyResult as e:
            with lock:  # 항공편(또는 3인 좌석)이 없는 날. 조회 자체는 된 것이라 막힌 것으로 세지 않는다
                results.setdefault(job, [])
                st["error"], st["streak"] = str(e), 0
                note(full, job, (how or ways[-1]) == "browser")
                note(failed, job, False)
        except google.Blocked as e:
            with lock:  # 접속 위치 때문에 막힌 것이라 더 물어도 같다
                st["error"], st["stop"] = str(e), True
        except Exception as e:
            with lock:
                st["error"], st["streak"] = str(e), st["streak"] + 1
                if job not in results:  # fast-flights 로는 답을 받았는데 Chrome 만 실패한 것은 실패로 적지 않는다
                    note(failed, job)
        return False

    def run(label, batch, how, pool=None) -> list[bool]:
        """batch 를 모두 묻고, 10% 마다 몇 건째인지 알린다."""
        t0, done, step = time.time(), [0], max(1, len(batch) // 10)

        def one(job):
            ok = ask(job, how)
            with lock:
                done[0] += 1
                n, hits = done[0], sum(1 for v in results.values() if v)
            if report and (n % step == 0 or n == len(batch)):
                report(f"{label} {n}/{len(batch)}건 ({100 * n // len(batch)}%) | 예산 안 {hits}건 | {time.time() - t0:.0f}초")
            return ok
        return list(pool.map(one, batch)) if pool else [one(job) for job in batch]

    jobs = jobs[:limit]
    try:
        if workers > 1 and ways[0] == "fast-flights":
            with ThreadPoolExecutor(workers) as pool:
                found = run("구글 확인", jobs, "fast-flights", pool)
            if "browser" in ways:
                st["streak"] = 0
                run("Chrome 으로 다시 확인", [job for job, ok in zip(jobs, found) if not ok], "browser")
        else:
            run("구글 확인", jobs, None)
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


def full_answers(store: dict) -> dict[str, str]:
    """Chrome 으로 끝까지 확인한 조합의 {키: 확인한 시각}. 이보다 먼저 확인한 구글 가격은 목록에서 바꾸거나 뺀다."""
    return {k: e["at"] for k, e in store.items() if isinstance(e, dict) and e.get("full") and e.get("at")}


def git(*args: str, cwd: Path | None = None) -> bool:
    r = subprocess.run(["git", *args], cwd=cwd or ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        print(f"git {' '.join(args)} 실패: {(r.stderr or r.stdout).strip()[:300]}", flush=True)
    return r.returncode == 0


def main_copy() -> Path | None:
    """origin/main 의 최신 내용을 풀어 둔 사본 폴더 (없으면 만든다). 실패하면 None.

    .git 안에 두는 별도 작업 폴더(git worktree)다. 여기서만 커밋하고 푸시하므로, 저장소 폴더에서
    다른 브랜치로 작업 중이어도 그 브랜치와 고치던 파일은 그대로이고, 올라가는 것은 구글 가격 커밋 하나뿐이다.
    이 사본은 gcheck 만 쓰며, 부를 때마다 origin/main 과 똑같이 되돌린다.
    """
    r = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=ROOT, capture_output=True, text=True)
    if r.returncode or not git("fetch", "-q", "origin", BRANCH):
        return None
    copy = (ROOT / r.stdout.strip()).resolve() / "gcheck-main"
    if not (copy / ".git").exists():
        git("worktree", "prune")  # 폴더만 지워진 옛 기록 정리
        return copy if git("worktree", "add", "-q", "--detach", str(copy), f"origin/{BRANCH}") else None
    return copy if git("reset", "-q", "--hard", f"origin/{BRANCH}", cwd=copy) else None


def apply_to_page(results: dict, cfg: dict, now: datetime, data_dir: Path = site.DATA_DIR, full: set = frozenset()) -> int:
    """이번에 확인한 구글 가격을 웹페이지 목록(docs/data/deals.json)에 바로 넣고, 고친 건수를 돌려준다.

    Actions 검색과 같은 조건으로 고른 조합만, 목록에 없거나 목록의 가격보다 쌀 때 넣는다 (이전 구글 가격은 새 가격으로 바꿈).
    Chrome 으로 끝까지 확인했는데(full) 조건에 맞는 조합이 없으면 목록의 이전 구글 가격을 뺀다. 이미 떠난 편은 넣지 않는다.
    텔레그램 알림은 보내지 않는다. 다음 Actions 검색이 이 가격을 다시 확인하면서 보낸다.
    """
    path = data_dir / "deals.json"
    if not path.exists():
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    by_id = {site.deal_id(d): d for d in data["deals"]}
    airports, stamp, n = cfg["airports"], now.isoformat(timespec="minutes"), 0
    for (o, d, t), options in results.items():
        best = best_round_trip(t, o, d, [replace(r, at=stamp) for r in options], int(cfg["budget_krw"]),
                               int(cfg.get("max_duration_minutes", 0)), japan=bool(airports.get(d, {}).get("japan")),
                               same_airline=bool(cfg.get("same_airline", False)), min_stay=float(cfg.get("min_stay_hours", 0)))
        if best and departed(best.out.date, best.out.dep_time, now):
            best = None
        k = schedule.key(o, d, t.depart, t.ret)
        old = by_id.get(k)
        if not best:
            if old and old.get("source") == "google" and (o, d, t) in full:
                del by_id[k]
                n += 1
            continue
        if old and old.get("source") != "google" and old["total"] <= best.total:
            continue
        by_id[best.key] = site.deal_dict(best, cfg["origins"][o].get("name", o), airports.get(d, {}).get("city", d),
                                         best.url, bool(old and old.get("new")))
        n += 1
    if n:
        data["deals"] = list(by_id.values())
        site._write("deals.json", data, data_dir)
    return n


def publish(write) -> bool:
    """main 사본을 최신으로 맞춘 뒤 write() 로 파일을 고쳐 올린다. Actions 가 그사이 먼저 올렸으면 다시 맞추고 다시 고친다."""
    for _ in range(3):
        copy = main_copy()  # 앞 시도에서 만든 커밋도 여기서 버려진다
        if copy is None:
            return False
        write()
        git("add", *FILES, cwd=copy)
        if not subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=copy).returncode:
            return True  # 바뀐 것이 없음
        if not git("commit", "-q", "-m", "구글 가격 갱신", cwd=copy):
            return False
        if git("push", "-q", "origin", f"HEAD:{BRANCH}", cwd=copy):
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--state-dir", default=str(ROOT / "state"), help="--no-push 일 때 읽고 쓸 기록 폴더 (올릴 때는 main 사본을 씀)")
    ap.add_argument("--limit", type=int, help="확인할 왕복 건수 (기본: config 의 google.max_per_run)")
    ap.add_argument("--method", choices=google.METHODS, help="구글을 읽는 방법 (기본: config 의 google.method)")
    ap.add_argument("--workers", type=int, help="fast-flights 조회를 동시에 몇 개 보낼지 (기본: config 의 google.workers)")
    ap.add_argument("--minutes", type=float, help="최대 시간(분) (기본: config 의 google.time_budget_min)")
    ap.add_argument("--origin", action="append", help="특정 출발지만 (반복 가능, 예: --origin CJJ)")
    ap.add_argument("--all", action="store_true",
                    help="후보만이 아니라 모든 노선×일정을 확인 (후보 먼저, 그다음 나머지. --limit 이 없으면 전부)")
    ap.add_argument("--no-push", action="store_true", help="저장소에 올리지 않고 이 폴더의 파일만 고침 (git 을 건드리지 않음)")
    args = ap.parse_args()
    push = not args.no_push
    # 올릴 때는 main 사본의 기록을 읽고 고친다. 이 폴더는 다른 브랜치이거나 고치는 중일 수 있다
    state, data_dir = Path(args.state_dir), site.DATA_DIR
    if push:
        copy = main_copy()
        if copy is None:
            return 1
        state, data_dir = copy / "state", copy / "docs" / "data"

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    gc = cfg.get("google") or {}
    google.configure(args.method or gc.get("method", "auto"))
    now = datetime.now(KST)
    end = cfg["end_date"] if isinstance(cfg["end_date"], date) else date.fromisoformat(str(cfg["end_date"]))
    budget, pax = int(cfg["budget_krw"]), cfg["passengers"]
    jobs = {schedule.key(o, d, t.depart, t.ret): (o, d, t)
            for t in weekend_trips(now.date(), end, cfg["trips"])
            for o, oc in cfg["origins"].items() for d in oc["destinations"]}
    known = jobs  # 기록 파일에서는 지금 검색하는 모든 조합을 남긴다 (--origin 으로 좁혀도 다른 출발지 기록을 지우지 않게)
    if args.origin:
        jobs = {k: j for k, j in jobs.items() if j[0] in args.origin}
    prices = {k: v for k, v in schedule.load(state / "candidates.json").items() if k in jobs}
    if args.all:  # 후보가 아닌 조합은 가격을 모르므로 후보 뒤에 둔다
        prices = {k: prices.get(k, float("inf")) for k in jobs}
    if not prices:
        print("후보 없음 (state/candidates.json 은 Actions 검색이 만든다)", flush=True)
        return 0
    asked = {k: v for k, v in schedule.load(state / "google.json").items() if k in jobs}
    keys = aviaseek.pick(prices, asked, args.limit or (len(prices) if args.all else int(gc.get("max_per_run", 30))))
    t0 = time.time()
    full, failed = set(), set()  # Chrome 으로 끝까지 확인한 조합, 답을 못 받은 조합
    results, error = try_google([jobs[k] for k in keys], pax, float(cfg.get("request_delay_sec", 1.0)),
                                t0 + float(args.minutes or gc.get("time_budget_min", 12)) * 60, limit=len(keys),
                                cap=budget, max_dur=int(cfg.get("max_duration_minutes", 0)),
                                workers=args.workers or int(gc.get("workers", 3)),
                                report=lambda text: print(text, flush=True), full=full, failed=failed)
    found = sum(1 for o in results.values() if o)
    print(f"구글 {len(results)}/{len(keys)}건 확인 ({time.time() - t0:.0f}초) | 예산 안 {found}건"
          + (f" | 마지막 오류: {error[:200]}" if error else ""), flush=True)
    if not results and not failed:
        return 1

    def write():  # main 사본을 새로 맞춘 뒤에 다시 불릴 수 있어서, 파일은 그때마다 새로 읽는다
        stamp = now.isoformat(timespec="minutes")
        asked = {k: v for k, v in schedule.load(state / "google.json").items() if k in known}
        store = {k: v for k, v in schedule.load(state / "google_deals.json").items() if k in known}
        for (o, d, t), options in results.items():
            k = schedule.key(o, d, t.depart, t.ret)
            asked[k] = stamp
            store[k] = {"at": stamp, "options": [to_dict(r) for r in sorted(options, key=lambda r: r.total)[:KEEP]],
                        "full": (o, d, t) in full}
        for o, d, t in failed:  # 답을 못 받은 조합도 물어본 것으로 적어 뒤로 보낸다 (안 그러면 매번 맨 앞에서 다른 조합을 막음)
            asked[schedule.key(o, d, t.depart, t.ret)] = stamp
        schedule.save(state / "google.json", asked)
        schedule.save(state / "google_deals.json", store)
        if gc.get("enabled", True):
            print(f"웹페이지 목록에 {apply_to_page(results, cfg, now, data_dir, full=full)}건 반영", flush=True)

    if not push:
        write()
    elif not publish(write):
        return 1
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())
