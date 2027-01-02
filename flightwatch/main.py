"""주말 항공권 검색 → 조건 맞으면 텔레그램 알림.

사용법:
  python -m flightwatch.main               # 검색 + 알림
  python -m flightwatch.main --dry-run     # 알림 대신 콘솔 출력, 기록 저장 안 함
  python -m flightwatch.main --dry-run --dest KIX --limit-weekends 2
  python -m flightwatch.main --list [--send]  # 마지막 검색의 예산 안 항공권 전체 목록 (검색 안 함)
"""

import json

import argparse
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml

from . import aviaseek, google, health, kiwi, notify, schedule, site, state as st
from .dates import weekend_trips
from .naver import RoundTrip, booking_url, search_round_trip
from .match import best_round_trip, sort_deals

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
PROBE = 3  # 네이버가 되는지 먼저 확인해 보는 건수


def log(*args):
    print(*args, flush=True)


def deliver(token: str, chat_id: str, msgs: list[str]) -> bool:
    """메시지를 모두 보냈으면 True. 텔레그램이 안 되더라도 검색 기록은 저장할 수 있게 오류를 올리지 않는다."""
    try:
        for m in msgs:
            notify.send(token, chat_id, m)
        return True
    except requests.RequestException as e:
        log(f"텔레그램 발송 실패: {type(e).__name__}")  # 오류 내용에는 토큰이 든 주소가 있을 수 있어 종류만
        return False


def show_list(send: bool) -> int:
    """웹페이지 데이터에 저장된 마지막 검색 결과를 날짜순으로 출력/발송."""
    path = site.DATA_DIR / "deals.json"
    if not path.exists():
        log("아직 검색 결과 없음")
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    today = datetime.now(KST).date().isoformat()
    deals = sorted((d for d in data["deals"] if d["depart"] >= today),
                   key=lambda d: (d["depart"], d["ret"], d["total"]))
    updated = datetime.fromisoformat(data["updated"])
    header = (f"📋 예산 안 항공권 전체 {len(deals)}건\n"
              f"{updated.month}/{updated.day} {updated:%H:%M} 검색 기준 · 3인 왕복 {data['budget']:,}원 이하 · 날짜순")
    if not deals:
        header += "\n\n지금은 조건에 맞는 항공권이 없어요."
    msgs = notify.chunk([notify.format_listed(d) for d in deals], header)
    token, chat_id = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if send and token and chat_id:
        for m in msgs:
            notify.send(token, chat_id, m)
        log(f"텔레그램 {len(msgs)}개 메시지 발송")
    else:
        if send:
            log("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID 없음 — 화면에만 출력")
        for m in msgs:
            log("-" * 40 + "\n" + m)
    return 0


def try_google(jobs, pax, delay, deadline, limit: int = 20, cap: int | None = None, max_dur: int | None = None) -> tuple[dict, str]:
    """구글 항공권 왕복 검색. 연달아 PROBE 번 실패하면 막힌 것으로 보고 그만둔다.

    cap(예산)을 넘는 가는 편은 오는 편을 받아 오지 않는다 (그 조합은 빈 목록).
    """
    results, error, streak = {}, "", 0
    ok_out = (lambda leg: leg.duration <= max_dur) if max_dur else None
    try:
        for o, d, t in jobs[:limit]:
            # 한 번도 답을 못 받았으면 첫 조합만 물어보고 그만둔다 (GitHub Actions 에서는 Google 이 늘 거절해서)
            if streak >= (PROBE if results else 1) or time.time() > deadline:
                break
            try:
                dep, ret = t.depart.isoformat(), t.ret.isoformat()
                combos = google.search_round_trip(o, d, dep, ret, pax, cap=cap, ok_out=ok_out, delay=delay)
                url = google.round_trip_url(o, d, dep, ret, pax)
                # 왕복 운임이라 편도별 가격은 없다 (0 이면 화면에서 숨김)
                results[(o, d, t)] = [RoundTrip(replace(a, price=0), replace(b, price=0), total, source="google", url=url)
                                      for a, b, total in combos]
                streak = 0
            except google.EmptyResult as e:
                # 항공편(또는 3인 좌석)이 없는 날. 조회 자체는 된 것이라 막힌 것으로 세지 않는다
                results[(o, d, t)] = []
                error, streak = str(e), 0
            except google.Blocked as e:
                error = str(e)  # 접속 위치 때문에 막힌 것이라 더 물어도 같다
                break
            except Exception as e:
                error, streak = str(e), streak + 1
    finally:
        google.close()
    return results, error


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--state", default=str(ROOT / "state" / "notified.json"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--origin", action="append", help="특정 출발지만 (반복 가능)")
    ap.add_argument("--dest", action="append", help="특정 목적지만 (반복 가능)")
    ap.add_argument("--limit-weekends", type=int, help="가까운 주말 N개만")
    ap.add_argument("--budget", type=int, help="예산 덮어쓰기 (테스트용)")
    ap.add_argument("--max-queries", type=int, help="이번 실행 조회 건수 (기본: config 의 max_queries_per_run)")
    ap.add_argument("--list", action="store_true", help="검색 없이 마지막 검색 결과 전체 목록")
    ap.add_argument("--send", action="store_true", help="--list 결과를 텔레그램으로")
    args = ap.parse_args()
    if args.list:
        return show_list(args.send)

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    today = datetime.now(KST).date()
    end = cfg["end_date"] if isinstance(cfg["end_date"], date) else date.fromisoformat(str(cfg["end_date"]))
    budget = args.budget or int(cfg["budget_krw"])
    max_dur = int(cfg["max_duration_minutes"])
    min_stay = float(cfg.get("min_stay_hours", 0))
    pax = cfg["passengers"]
    delay = float(cfg.get("request_delay_sec", 1.0))
    airports = cfg["airports"]

    trips = weekend_trips(today, end, cfg["trips"])
    if args.limit_weekends:
        week = lambda t: t.depart.isocalendar()[:2]  # 금·토 출발은 같은 주
        weeks = sorted({week(t) for t in trips})[: args.limit_weekends]
        trips = [t for t in trips if week(t) in weeks]
    if not trips:
        log(f"검색할 일정 없음 (오늘 {today}, 종료 {end}) — 종료")
        return 0

    routes = [(o, d) for o, oc in cfg["origins"].items() if not args.origin or o in args.origin
              for d in oc["destinations"] if not args.dest or d in args.dest]
    shards = int(cfg.get("shards", 1))
    if shards > 1:
        idx = int(time.time() // (4 * 3600)) % shards
        routes = [r for i, r in enumerate(routes) if i % shards == idx]
        log(f"샤드 {idx + 1}/{shards}")
    log(f"오늘 {today} | 일정 {len(trips)}개 | 노선 {len(routes)}개 | 예산 {budget:,}원")

    pool = ThreadPoolExecutor(max_workers=int(cfg.get("workers", 3)))
    stats = {"ok": 0, "fail": 0, "empty": 0}
    errors: list[str] = []
    # 이 시간이 지나면 남은 조회를 건너뜀 (Actions 제한 시간 전에 기록을 저장하도록)
    deadline = time.time() + float(cfg.get("time_budget_min", 30)) * 60

    def search(o, d, t):
        if time.time() > deadline:
            raise TimeoutError("검색 시간 초과로 건너뜀")
        return search_round_trip(o, d, t.depart.isoformat(), t.ret.isoformat(), pax, retries=1, delay=delay)

    # 노선 × 일정 조합 중 이번 실행에 확인할 것만 고른다 (네이버는 실행 한 번에 50건까지만 답함)
    t0 = time.time()
    all_jobs = {schedule.key(o, d, t.depart, t.ret): (o, d, t)
                for t in sorted(trips, key=lambda t: t.depart) for o, d in routes}
    hist_path = Path(args.state).parent / "searched.json"
    history = schedule.prune(schedule.load(hist_path), set(all_jobs))
    now = datetime.now(KST)
    limit = args.max_queries or int(cfg.get("max_queries_per_run", 45))
    # 1) Kiwi.com 으로 전체를 훑어 후보만 추림
    prices: dict[str, int] = {}
    swept = False
    sw = kiwi.Sweep()
    kc = cfg.get("kiwi") or {}
    if kc.get("enabled"):
        sw = kiwi.sweep(routes, trips, pax, cap=int(budget * float(kc.get("price_margin", 1.2))),
                        deadline=t0 + float(kc.get("time_budget_min", 8)) * 60)
        for (o, d, dep, ret), price in sw.prices.items():
            k = f"{o}-{d}-{dep}-{ret}"
            if k in all_jobs:
                prices[k] = round(price)
        swept = sw.failed * 2 < sw.total  # 절반 넘게 실패하면 못 믿으므로 아래에서 네이버 순환 조회로 채움
        log(f"Kiwi.com 훑기 ({time.time() - t0:.0f}초, 호출 {sw.calls}번) | 묶음 {sw.total}개 중 실패 {sw.failed}개 | 후보 {len(prices)}개")
    # 2) 후보를 네이버로 확인. 남는 몫은 오래된 조합 순환 (훑기가 됐으면 조금만)
    picked = schedule.pick_candidates(prices, history, now, budget, limit, float(kc.get("recheck_hours", 6)))
    n_cand = len(picked)
    room = limit - n_cand
    if swept:
        room = min(room, int(kc.get("rotate_per_run", 10)))
    picked += schedule.pick([k for k in all_jobs if k not in set(picked)], history, now, budget, room)
    log(f"조합 {len(all_jobs)}개 중 네이버로 {len(picked)}개 확인 (후보 {n_cand}개 + 순환 {len(picked) - n_cand}개)")
    jobs = [all_jobs[k] for k in picked]
    results: dict = {}

    def check(batch):
        futures = {job: pool.submit(search, *job) for job in batch}
        for k, f in futures.items():
            try:
                results[k] = f.result()
                stats["ok"] += 1
                if not results[k]:
                    stats["empty"] += 1
            except Exception as e:
                stats["fail"] += 1
                errors.append(str(e))

    # 네이버가 막혔거나 장애면 전부 실패하므로, 몇 건만 먼저 물어보고 모두 실패하면 그만둔다
    check(jobs[:PROBE])
    if stats["ok"] or not stats["fail"] or not swept:
        check(jobs[PROBE:])
    else:
        log("네이버가 응답하지 않아 나머지 조회는 건너뜀")
    pool.shutdown()
    log(f"왕복 {stats['ok'] + stats['fail']}건 조회 ({time.time() - t0:.0f}초) | 실패 {stats['fail']}건 | 직항 없음 {stats['empty']}건")

    def pick_best(o, d, t, options, limit_):
        return best_round_trip(t, o, d, options, limit_, max_dur, japan=bool(airports.get(d, {}).get("japan")),
                               same_airline=bool(cfg.get("same_airline", False)), min_stay=min_stay)

    deals = []
    for (o, d, t), options in results.items():
        cheapest = pick_best(o, d, t, options, 10 ** 12)  # 예산과 상관없이 최저가 (다음 조회 순서를 정하는 데 씀)
        k = schedule.key(o, d, t.depart, t.ret)
        schedule.record(history, k, now, cheapest.total if cheapest else None, prices.get(k))
        if cheapest and cheapest.total <= budget:
            deals.append(cheapest)
    found = sum(len(v) for v in results.values())
    reason = health.problem(stats["ok"], stats["fail"], found)
    searched = {schedule.key(o, d, t.depart, t.ret) for o, d, t in results}

    # 네이버 조회가 안 되는데 Kiwi.com 훑기는 됐으면, 훑으면서 받은 항공편으로 목록을 대신 만든다
    fallback = reason is not None and swept
    if fallback:
        if not found:
            searched = set()  # 전부 0건이면 믿을 수 없는 답이므로 조회하지 않은 것으로 봄
        by_key = {}
        # 구글도 매번 다시 시도한다. 되면 Kiwi.com 과 비교해 싼 쪽을 씀
        # 실행마다 확인한 지 오래된 후보부터 (기록: state/google.json)
        gc = cfg.get("google") or {}
        g_path = Path(args.state).parent / "google.json"
        g_asked = {k: v for k, v in schedule.load(g_path).items() if k in all_jobs}
        g_keys = aviaseek.pick(prices, g_asked, history, now, int(gc.get("max_per_run", 30)), site.KEEP_HOURS) if gc.get("enabled", True) else []
        t1 = time.time()
        g_results, g_error = try_google([all_jobs[k] for k in g_keys], pax, delay,
                                        min(deadline, t1 + float(gc.get("time_budget_min", 12)) * 60), limit=len(g_keys),
                                        cap=budget, max_dur=max_dur)
        log(f"구글 {len(g_results)}/{len(g_keys)}건 성공 ({time.time() - t1:.0f}초)" + (f" | 마지막 오류: {g_error[:200]}" if g_error else ""))
        for job, options in g_results.items():
            g_asked[schedule.key(job[0], job[1], job[2].depart, job[2].ret)] = now.isoformat(timespec="minutes")
            best = pick_best(*job, options, budget)
            if best:
                by_key[best.key] = best
        if not args.dry_run:
            schedule.save(g_path, g_asked)
        ac = cfg.get("aviaseek") or {}
        if ac.get("enabled"):
            asked_path = Path(args.state).parent / "aviaseek.json"
            asked = {k: v for k, v in schedule.load(asked_path).items() if k in all_jobs}
            rate = aviaseek.usd_rate(sw.options, pax, 3000)
            keys = aviaseek.pick(prices, asked, history, now, int(ac.get("max_per_run", 9)), site.KEEP_HOURS) if rate else []
            a_results, a_error = aviaseek.check(keys, all_jobs, pax, aviaseek.known_flights(sw.options, site.load_deals()),
                                                rate, deadline)
            log(f"AviaSeek {len(a_results)}/{len(keys)}건 성공 (환율 {rate and round(rate)}원)"
                + (f" | 마지막 오류: {a_error[:200]}" if a_error else ""))
            for k, options in a_results.items():
                asked[k] = now.isoformat(timespec="minutes")
                best = pick_best(*all_jobs[k], options, budget)
                if best and (k not in by_key or best.total < by_key[k].total):
                    by_key[k] = best
            if not args.dry_run:
                schedule.save(asked_path, asked)
        for key_, options in sw.options.items():
            k = "-".join(key_)
            if k in all_jobs and k not in searched:
                best = pick_best(*all_jobs[k], options, budget)
                if best and (k not in by_key or best.total < by_key[k].total):
                    by_key[k] = best
        show, drop = site.blend(site.load_deals(), {k: d.total for k, d in by_key.items()},
                                {"-".join(m) for m in sw.missed}, history, now)
        deals += [by_key[k] for k in show]
        searched |= drop | show
        log(f"네이버 대신 다른 곳 가격 사용: 조건 충족 {len(by_key)}건 중 {len(show)}건을 목록에 넣음")
    deals = sort_deals(deals)
    log(f"조건 충족 {len(deals)}건")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")

    # 검색이 고장 난 듯하면 경고 (하루 한 번) — 대부분 실패했거나, 성공했는데 항공편이 하나도 없을 때
    broken = reason is not None and not fallback
    alert_path = Path(args.state).parent / "alert.json"
    if broken:
        msg = (f"⚠️ 항공권 검색이 제대로 안 되고 있어요\n{reason}\n"
               f"웹페이지 목록은 이전 결과를 그대로 둡니다."
               + (f"\n예: {errors[0][:300]}" if errors else ""))
        log(msg)
        now = datetime.now(KST)
        if not args.dry_run and token and chat_id and health.should_alert(alert_path, now):
            if deliver(token, chat_id, [msg]):
                health.mark_alerted(alert_path, now)
    elif fallback:
        log(f"네이버 조회 실패 — {reason}" + (f"\n예: {errors[0][:300]}" if errors else ""))
        if not args.dry_run and token and chat_id and not health.in_fallback(alert_path) and deliver(token, chat_id, [
                "ℹ️ 네이버 항공권 조회가 안 돼서, 다시 될 때까지 Kiwi.com 같은 다른 곳 가격으로 대신 알려드려요.\n"
                "네이버보다 비싸게 나오거나 빠지는 항공사가 있을 수 있어요."]):
            health.mark_alerted(alert_path, now, mode="kiwi")
    elif not args.dry_run:
        if health.in_fallback(alert_path) and token and chat_id:
            deliver(token, chat_id, ["✅ 네이버 항공권 조회가 다시 돼요. 다른 곳 가격은 차례로 네이버 가격으로 바뀌어요."])
        health.clear(alert_path)

    state_path = Path(args.state)
    state = st.prune(st.load(state_path), today)
    fresh = st.select_new(deals, state, float(cfg.get("renotify_drop_ratio", 0.05)))
    log(f"새 알림 대상 {len(fresh)}건")

    url_of = lambda d: d.url or booking_url(d.origin, d.dest, d.trip.depart.isoformat(), d.trip.ret.isoformat(), pax)
    city_of = lambda d: airports.get(d.dest, {}).get("city", d.dest)
    origin_name_of = lambda d: cfg["origins"][d.origin].get("name", d.origin)

    # 웹페이지용 목록: 이번에 검색한 일정만 갱신 (고장 난 실행은 이전 목록 유지)
    if not args.dry_run and not broken:
        # 조회가 실패(시간 초과 포함)한 일정은 searched 에 없어서 이전 결과가 남는다
        site.write_deals([site.deal_dict(d, origin_name_of(d), city_of(d), url_of(d), d in fresh, now) for d in deals],
                         searched, datetime.now(KST), budget, pax, end.isoformat(), partial=stats["fail"] > 0 and not fallback,
                         min_stay=min_stay, fallback=fallback)

    unsent = False
    if fresh:
        blocks = [
            notify.format_deal(
                d,
                city=city_of(d),
                origin_name=origin_name_of(d),
                url=url_of(d),
                prev_total=state.get(d.key, {}).get("total"),
            )
            for d in fresh
        ]
        msgs = notify.chunk(blocks, f"✈️ 조건 맞는 항공권 {len(fresh)}건 (예산 {budget:,}원 이하)")
        if args.dry_run:
            for m in msgs:
                log("-" * 40 + "\n" + m)
        elif token and chat_id:
            if deliver(token, chat_id, msgs):
                log(f"텔레그램 {len(msgs)}개 메시지 발송")
                st.record(state, fresh)  # 보낸 것만 기록
            else:
                unsent = True
                for d in fresh:  # 다음 실행에서 바로 다시 확인하고 알리도록
                    if d.source == "naver":
                        history.pop(d.key, None)
        else:
            log("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID 없음 — 발송 생략")

    if not args.dry_run:
        st.save(state_path, state)
        schedule.save(hist_path, history)
    return 1 if unsent else 0  # 기록은 저장하되, 알림을 못 보낸 것은 실행 실패로 표시


if __name__ == "__main__":
    sys.exit(main())
