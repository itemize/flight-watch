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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import health, notify, site, state as st
from .dates import weekend_trips
from .google import EmptyResult, Leg, round_trip_url, search_one_way
from .match import best_deal, ok_leg, sort_deals

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))


def log(*args):
    print(*args, flush=True)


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
    max_dur = int(cfg["max_duration_minutes"])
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
    failed: set = set()  # 조회가 실패한 (구간, 날짜) — 이 일정은 이전 목록을 유지
    # 이 시간이 지나면 남은 조회를 건너뜀 (Actions 제한 시간 전에 기록을 저장하도록)
    deadline = time.time() + float(cfg.get("time_budget_min", 30)) * 60

    def search(*a):
        if time.time() > deadline:
            raise TimeoutError("검색 시간 초과로 건너뜀")
        return search_one_way(*a, delay=delay)

    def run(jobs: dict) -> dict:
        futures = {k: pool.submit(search, *k[:3], pax, k[3]) for k in jobs}
        out = {}
        for k, f in futures.items():
            try:
                out[k] = f.result()
                stats["ok"] += 1
            except EmptyResult:
                # 다시 조회해도 0건: 직항이 없는 노선이거나 Google이 빈 결과를 준 것. 이전 목록은 유지
                out[k] = []
                failed.add(k)
                stats["empty"] += 1
            except Exception as e:
                out[k] = []
                failed.add(k)
                stats["fail"] += 1
                errors.append(str(e))
        return out

    # 1단계: 가는 편 (출발지→목적지)
    t0 = time.time()
    out_jobs = {(o, d, t.depart.isoformat(), t.min_depart_hour) for o, d in routes for t in trips}
    outs = run(out_jobs)
    log(f"가는 편 {len(out_jobs)}건 조회 ({time.time() - t0:.0f}초)")

    # 2단계: 오는 편 — 가는 편 최저가가 예산 안에 드는 경우만
    def cheapest_out(o, d, t) -> int | None:
        legs = [l for l in outs.get((o, d, t.depart.isoformat(), t.min_depart_hour), [])
                if ok_leg(l, max_dur, t.min_depart_hour)]
        return min((l.price for l in legs), default=None)

    need_back = {(d, o, t.ret.isoformat(), 0) for o, d in routes for t in trips
                 if (p := cheapest_out(o, d, t)) is not None and p < budget}
    t0 = time.time()
    backs = run(need_back)
    log(f"오는 편 {len(need_back)}건 조회 ({time.time() - t0:.0f}초) | 실패 {stats['fail']}건 | 0건 {stats['empty']}건")
    pool.shutdown()

    deals = []
    for o, d in routes:
        for t in trips:
            out_legs: list[Leg] = outs.get((o, d, t.depart.isoformat(), t.min_depart_hour), [])
            back_legs: list[Leg] = backs.get((d, o, t.ret.isoformat(), 0), [])
            deal = best_deal(t, o, d, out_legs, back_legs, budget, max_dur,
                             japan=bool(airports.get(d, {}).get("japan")),
                             same_airline=bool(cfg.get("same_airline", False)))
            if deal:
                deals.append(deal)
    deals = sort_deals(deals)
    log(f"조건 충족 {len(deals)}건")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")

    # 검색이 고장 난 듯하면 경고 (하루 한 번) — 대부분 실패했거나, 성공했는데 항공편이 하나도 없을 때
    legs_found = sum(len(v) for v in outs.values())
    reason = health.problem(stats["ok"] + stats["empty"], stats["fail"], legs_found)
    broken = reason is not None
    alert_path = Path(args.state).parent / "alert.json"
    if broken:
        msg = (f"⚠️ 항공권 검색이 제대로 안 되고 있어요\n{reason}\n"
               f"웹페이지 목록은 이전 결과를 그대로 둡니다."
               + (f"\n예: {errors[0][:300]}" if errors else ""))
        log(msg)
        now = datetime.now(KST)
        if not args.dry_run and token and chat_id and health.should_alert(alert_path, now):
            notify.send(token, chat_id, msg)
            health.mark_alerted(alert_path, now)
    elif not args.dry_run:
        health.clear(alert_path)

    state_path = Path(args.state)
    state = st.prune(st.load(state_path), today)
    fresh = st.select_new(deals, state, float(cfg.get("renotify_drop_ratio", 0.05)))
    log(f"새 알림 대상 {len(fresh)}건")

    url_of = lambda d: round_trip_url(d.origin, d.dest, d.trip.depart.isoformat(), d.trip.ret.isoformat(), pax)
    city_of = lambda d: airports.get(d.dest, {}).get("city", d.dest)
    origin_name_of = lambda d: cfg["origins"][d.origin].get("name", d.origin)

    # 웹페이지용 목록: 이번에 검색한 일정만 갱신 (고장 난 실행은 이전 목록 유지)
    if not args.dry_run and not broken:
        # 조회가 실패(시간 초과 포함)한 일정은 '검색 안 함'으로 보고 이전 결과를 남긴다
        searched = {f"{o}-{d}-{t.depart}-{t.ret}" for o, d in routes for t in trips
                    if (o, d, t.depart.isoformat(), t.min_depart_hour) not in failed
                    and (d, o, t.ret.isoformat(), 0) not in failed}
        site.write_deals([site.deal_dict(d, origin_name_of(d), city_of(d), url_of(d), d in fresh) for d in deals],
                         searched, datetime.now(KST), budget, pax, end.isoformat(), partial=stats["fail"] > 0)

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
            for m in msgs:
                notify.send(token, chat_id, m)
            log(f"텔레그램 {len(msgs)}개 메시지 발송")
            st.record(state, fresh)  # 보낸 것만 기록
        else:
            log("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID 없음 — 발송 생략")

    if not args.dry_run:
        st.save(state_path, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
