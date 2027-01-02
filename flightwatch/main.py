"""주말 항공권 검색 → 조건 맞으면 텔레그램 알림.

사용법:
  python -m flightwatch.main               # 검색 + 알림
  python -m flightwatch.main --dry-run     # 알림 대신 콘솔 출력, 기록 저장 안 함
  python -m flightwatch.main --dry-run --dest KIX --limit-weekends 2
  python -m flightwatch.main --list [--send]  # 마지막 검색의 예산 안 항공권 전체 목록 (검색 안 함)
"""

import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml

from . import aviaseek, gcheck, google, health, kiwi, naver, notify, schedule, site, state as st
from .dates import weekend_trips
from .match import best_round_trip, departed, sort_deals

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))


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
    now = datetime.now(KST)
    deals = sorted((d for d in data["deals"] if not departed(d["out"]["date"], d["out"]["dep"], now)),
                   key=lambda d: (d["depart"], d["ret"], d["total"]))
    updated = datetime.fromisoformat(data["updated"])
    header = (f"📋 예산 안 항공권 전체 {len(deals)}건\n"
              f"{updated.month}/{updated.day} {updated:%H:%M} 검색 기준 · 3인 왕복 {data['budget']:,}원 이하 · 날짜순")
    if not deals:
        header += "\n\n지금은 조건에 맞는 항공권이 없어요."
    msgs = notify.chunk([notify.format_listed(d, old=not site.recent(d.get("checked"), now)) for d in deals], header)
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--state", default=str(ROOT / "state" / "notified.json"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--origin", action="append", help="특정 출발지만 (반복 가능)")
    ap.add_argument("--dest", action="append", help="특정 목적지만 (반복 가능)")
    ap.add_argument("--limit-weekends", type=int, help="가까운 주말 N개만")
    ap.add_argument("--budget", type=int, help="예산 덮어쓰기 (테스트용)")
    ap.add_argument("--list", action="store_true", help="검색 없이 마지막 검색 결과 전체 목록")
    ap.add_argument("--send", action="store_true", help="--list 결과를 텔레그램으로")
    args = ap.parse_args()
    if args.list:
        return show_list(args.send)

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    today = datetime.now(KST).date()
    end = cfg["end_date"] if isinstance(cfg["end_date"], date) else date.fromisoformat(str(cfg["end_date"]))
    budget = args.budget or int(cfg["budget_krw"])
    max_dur = int(cfg.get("max_duration_minutes", 0))
    min_stay = float(cfg.get("min_stay_hours", 0))
    pax = cfg["passengers"]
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
    log(f"오늘 {today} | 일정 {len(trips)}개 | 노선 {len(routes)}개 | 예산 {budget:,}원")

    # 이 시간이 지나면 남은 조회를 건너뜀 (Actions 제한 시간 전에 기록을 저장하도록)
    t0 = time.time()
    deadline = t0 + float(cfg.get("time_budget_min", 30)) * 60
    all_jobs = {schedule.key(o, d, t.depart, t.ret): (o, d, t)
                for t in sorted(trips, key=lambda t: t.depart) for o, d in routes}
    state_dir = Path(args.state).parent
    now = datetime.now(KST)

    def pick_best(o, d, t, options):
        return best_round_trip(t, o, d, options, budget, max_dur, japan=bool(airports.get(d, {}).get("japan")),
                               same_airline=bool(cfg.get("same_airline", False)), min_stay=min_stay)

    # 1) Kiwi.com 으로 전체 노선×주말을 훑는다. 여기서 받은 항공편이 목록의 바탕이고, 후보 가격은 구글·AviaSeek·네이버 확인 순서에 쓴다
    kc = cfg.get("kiwi") or {}
    sw = kiwi.sweep(routes, trips, pax, cap=int(budget * float(kc.get("price_margin", 1.2))),
                    deadline=t0 + float(kc.get("time_budget_min", 8)) * 60, report=log,
                    group=int(kc.get("group", 5)))
    prices = {k: round(price) for (o, d, dep, ret), price in sw.prices.items() if (k := f"{o}-{d}-{dep}-{ret}") in all_jobs}
    log(f"Kiwi.com 훑기 ({time.time() - t0:.0f}초, 호출 {sw.calls}번) | 묶음 {sw.total}개 중 실패 {sw.failed}개, 시간 부족 {sw.skipped}개 | 후보 {len(prices)}개")
    # 이번에 답을 못 받은 조합(실패, 시간 부족)은 이전 후보 가격을 그대로 둔다
    old_prices = schedule.load(Path(args.state).parent / "candidates.json")
    prices = {**{k: old_prices[k] for k in ("-".join(x) for x in sw.missed) if k in old_prices and k in all_jobs}, **prices}
    reason = health.problem(sw.total - sw.failed - sw.skipped, sw.failed, len(sw.options), skipped=sw.skipped)  # 훑기를 못 믿으면 이전 목록을 그대로 둔다

    deals, searched = [], set()
    if reason is None:
        if not args.dry_run and not (args.origin or args.dest or args.limit_weekends):
            schedule.save(state_dir / "candidates.json", prices)  # PC 의 구글 확인(gcheck.py)이 읽음
        by_key = {}

        def offer(k, options):  # 조합마다 가장 싼 곳의 가격을 쓴다
            best = pick_best(*all_jobs[k], options) if k in all_jobs else None
            if best and (k not in by_key or best.total < by_key[k].total):
                by_key[k] = best

        # 2) 구글 가격은 집 PC 에서 확인해 올려 둔 것을 쓴다 (GitHub Actions 에서는 Google 이 조회를 거절함 → gcheck.py)
        gc = cfg.get("google") or {}
        g_store = schedule.load(state_dir / "google_deals.json") if gc.get("enabled", True) else {}
        g_seen = gcheck.fresh(g_store, now, float(gc.get("fresh_hours", 12)))
        # 같은 출처가 다시 답한 조합: 이전 목록의 그 출처 가격은 더 믿지 않는다 (site.blend)
        reasked = {"google": gcheck.full_answers(g_store), "aviaseek": {}, "naver": {}}
        for k, options in g_seen.items():
            offer(k, options)
        log(f"구글(PC에서 확인한 가격) {len(g_seen)}건 중 조건 충족 {len(by_key)}건")
        # 3) AviaSeek 은 하루 50건까지라 실행마다 몇 건만 확인. 목록에 있는 AviaSeek 가격 중 오래돼 가는 것부터 다시 묻는다
        ac = cfg.get("aviaseek") or {}
        if ac.get("enabled"):
            asked_path = state_dir / "aviaseek.json"
            asked = {k: v for k, v in schedule.load(asked_path).items() if k in all_jobs}
            rate = aviaseek.usd_rate(sw.options, pax, 3000)
            a_due = site.stale(site.load_deals(), "aviaseek", asked, now, all_jobs)
            keys = aviaseek.pick(prices, asked, int(ac.get("max_per_run", 9)), a_due) if rate else []
            a_failed, a0 = [], time.time()
            a_results, a_error = aviaseek.check(keys, all_jobs, pax, aviaseek.known_flights(sw.options, site.load_deals()),
                                                rate, min(deadline, a0 + float(ac.get("time_budget_min", 8)) * 60), failed=a_failed)
            log(f"AviaSeek {len(a_results)}/{len(keys)}건 성공 ({time.time() - a0:.0f}초, 환율 {rate and round(rate)}원, "
                f"다시 확인할 가격 {len(a_due)}건 중 {len(set(a_due) & set(keys))}건)"
                + (f" | 마지막 오류: {a_error[:200]}" if a_error else ""))
            stamp = now.isoformat(timespec="minutes")
            for k, options in a_results.items():
                asked[k] = reasked["aviaseek"][k] = stamp
                offer(k, options)
            for k in a_failed:  # 실패한 조합도 물어본 것으로 적어 뒤로 보낸다 (안 그러면 매번 맨 앞에서 다른 조합을 막음)
                asked[k] = stamp
            if not args.dry_run:
                schedule.save(asked_path, asked)
        # 4) 네이버 항공권도 실행마다 몇 건만 확인 (조회 한 번에 15~20초. baenggipyo 가 깔려 있을 때만)
        nc = cfg.get("naver") or {}
        if nc.get("enabled") and not naver.available():
            log("네이버 확인 건너뜀: baenggipyo 가 없음 (pip install -r requirements-naver.txt)")
        elif nc.get("enabled"):
            asked_path = state_dir / "naver.json"
            asked = {k: v for k, v in schedule.load(asked_path).items() if k in all_jobs}
            keys = aviaseek.pick(prices, asked, int(nc.get("max_per_run", 20)))
            n_failed, n0 = [], time.time()
            n_results, n_error = naver.check(keys, all_jobs, pax, min(deadline, n0 + float(nc.get("time_budget_min", 8)) * 60),
                                             lambda job, options: pick_best(*job, options), failed=n_failed, progress=log)
            log(f"네이버 {len(n_results)}/{len(keys)}건 성공 ({time.time() - n0:.0f}초)"
                + (f" | 마지막 오류: {n_error[:200]}" if n_error else ""))
            stamp = now.isoformat(timespec="minutes")
            for k, options in n_results.items():
                asked[k] = reasked["naver"][k] = stamp
                offer(k, options)
            for k in n_failed:
                asked[k] = stamp
            if not args.dry_run:
                schedule.save(asked_path, asked)
        # 5) Kiwi.com 이 준 항공편
        for key_, options in sw.options.items():
            offer("-".join(key_), options)
        show, drop = site.blend(site.load_deals(), {k: d.total for k, d in by_key.items()},
                                {"-".join(m) for m in sw.missed}, now,
                                refreshed={k for k, d in by_key.items() if d.source == "google"}, reasked=reasked)
        # 오늘 출발인데 이미 떠난 편은 알리지도 목록에 넣지도 않는다
        deals = sort_deals([by_key[k] for k in show if not departed(by_key[k].out.date, by_key[k].out.dep_time, now)])
        searched = drop | show
        log(f"조건 충족 {len(by_key)}건 중 {len(show)}건을 목록에 넣음 (나머지는 이전에 확인한 더 싼 가격을 유지)")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")

    # Kiwi.com 훑기를 믿을 수 없으면 경고 (하루 한 번) — 절반 넘게 실패했거나 시간이 모자랐거나, 성공했는데 항공편이 하나도 없을 때
    broken = reason is not None
    alert_path = state_dir / "alert.json"
    if broken:
        msg = f"⚠️ 항공권 검색이 제대로 안 되고 있어요\nKiwi.com {reason}\n웹페이지 목록은 이전 결과를 그대로 둡니다."
        log(msg)
        if not args.dry_run and token and chat_id and health.should_alert(alert_path, now):
            if deliver(token, chat_id, [msg]):
                health.mark_alerted(alert_path, now)
    elif not args.dry_run:
        health.clear(alert_path)

    state_path = Path(args.state)
    state = st.prune(st.load(state_path), today)
    fresh = st.select_new(deals, state, float(cfg.get("renotify_drop_ratio", 0.05)))
    log(f"새 알림 대상 {len(fresh)}건")

    url_of = lambda d: d.url or google.round_trip_url(d.origin, d.dest, d.trip.depart.isoformat(), d.trip.ret.isoformat(), pax)
    city_of = lambda d: airports.get(d.dest, {}).get("city", d.dest)
    origin_name_of = lambda d: cfg["origins"][d.origin].get("name", d.origin)

    # 웹페이지용 목록: 이번에 답을 받은 일정만 갱신 (고장 난 실행은 이전 목록 유지)
    if not args.dry_run and not broken:
        site.write_deals([site.deal_dict(d, origin_name_of(d), city_of(d), url_of(d), d in fresh, now) for d in deals],
                         searched, datetime.now(KST), budget, pax, end.isoformat(), partial=sw.failed + sw.skipped > 0,
                         min_stay=min_stay)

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
                unsent = True  # 기록하지 않았으므로 다음 실행에서 다시 알린다
        else:
            log("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID 없음 — 발송 생략")

    if not args.dry_run:
        st.save(state_path, state)
    return 1 if unsent else 0  # 기록은 저장하되, 알림을 못 보낸 것은 실행 실패로 표시


if __name__ == "__main__":
    sys.exit(main())
