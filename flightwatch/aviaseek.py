"""AviaSeek 공개 MCP 서버 (https://aviaseek.com/mcp, 키 없음) 로 왕복 직항 가격 확인.

Kiwi.com 보다 싼 가격이 나올 때가 많지만
- 하루 50건(IP 기준)까지라 실행마다 몇 건만 묻는다.
- 원화를 지원하지 않아 달러로 받고, Kiwi.com 의 같은 항공편 원화/달러 가격으로 환율을 구한다.
- 시각이 UTC 이고, 도착 공항과 오는 편의 항공사·편명을 알려주지 않는다. 그래서 같은 노선에서 실제로 다니는 편
  (Kiwi.com 결과와 이전 목록)과 맞춰 보고, 확실히 맞는 것만 쓴다.
"""

import json
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median

import requests

from . import kiwi
from .dates import Trip
from .google import Leg
from .match import RoundTrip, airline_code

URL = "https://aviaseek.com/mcp"
HEADERS = {"accept": "application/json, text/event-stream"}


class AviaError(Exception):
    pass


class QuotaError(AviaError):
    """하루 또는 1분 한도를 넘김. 더 묻지 않는다."""


def decode(raw: bytes) -> dict:
    text = raw.decode("utf-8", "replace")
    try:
        msg = json.loads(text[text.index("data:") + 5:] if "data:" in text[:60] else text)
        if "error" in msg:
            kind = QuotaError if msg["error"].get("code") in (-32029, -32030) else AviaError
            raise kind(str(msg["error"].get("message"))[:200])
        res = msg["result"]
        data = res.get("structuredContent") or json.loads(res["content"][0]["text"])
        if data.get("status") not in ("success", "partial"):
            raise AviaError(str(data.get("error"))[:200])
        return data
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        raise AviaError(f"알 수 없는 응답: {text[:100]}") from e


def _call(args: dict) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "searchFlights", "arguments": args}}
    try:
        r = requests.post(URL, json=body, headers=HEADERS, timeout=60)
    except requests.RequestException as e:
        raise AviaError(str(e)) from e
    if r.status_code == 429:
        raise QuotaError("조회 한도 초과")
    return decode(r.content)


def query(origin: str, dest: str, depart: str, ret: str, pax: dict, polls: int = 8, wait: float = 4.0) -> dict:
    args = {"origin": origin, "destination": dest, "departure_date": depart, "return_date": ret,
            "adults": pax.get("adults", 1), "children": pax.get("children", 0), "currency": "USD",
            "limit": 100, "filters": {"direct_only": True}}
    data = _call(args)
    for _ in range(polls):  # 검색이 끝날 때까지 같은 검색을 이어서 확인 (한도에 들어가지 않음)
        if data.get("is_complete"):
            break
        time.sleep(wait)
        data = _call({**args, "search_id": data["search_id"]})
    if not data.get("is_complete"):
        raise AviaError("검색이 끝나지 않음")
    # 싼 순으로 100건씩 오는데 앞쪽이 항공사가 섞인 왕복으로 찰 수 있어 몇 쪽 더 본다 (같은 검색이라 한도에 안 들어감)
    page = data
    for _ in range(3):
        if not page.get("has_more"):
            break
        page = _call({**args, "search_id": data["search_id"], "offset": page["next_offset"]})
        data["results"] += page["results"]
    return data


def known_flights(options: dict, deals: list[dict]) -> dict:
    """실제로 다니는 편. {(출발, 도착): {Leg, ...}}"""
    known = defaultdict(set)
    for rts in options.values():
        for rt in rts:
            for leg in (rt.out, rt.back):
                known[(leg.origin, leg.dest)].add(leg)
    for d in deals:
        for l, o, t in ((d["out"], d["origin"], d["dest"]), (d["back"], d["dest"], d["origin"])):
            known[(o, t)].add(Leg(o, t, l["date"], l["dep"], l["arr"], l["duration"], l["airline"], l["flight_no"], 0))
    return known


def _offset(leg: Leg) -> int:
    """도착지와 출발지의 시차(분)."""
    m = lambda s: int(s[:2]) * 60 + int(s[3:])
    diff = (m(leg.arr_time) - m(leg.dep_time) - leg.duration) % 1440
    return diff - 1440 if diff > 720 else diff


def to_round_trips(data: dict, origin: str, dest: str, known: dict, rate: float) -> list[RoundTrip]:
    outs = {l.flight_no: l for l in known.get((origin, dest), ())}
    backs = known.get((dest, origin), ())
    utc = lambda s: datetime.fromisoformat(s[:19])
    found = []
    for r in data.get("results", []):
        try:
            code = r["airline_code"]
            seen = outs.get(f"{code}{r['flight_number']}")
            if r["currency"] != "USD" or r["transfers"] != 0 or r["origin"] != origin or r["destination"] != origin or not seen:
                continue
            here, there = timedelta(hours=9), timedelta(hours=9, minutes=_offset(seen))
            dep, b_dep, b_arr = utc(r["departure_at"]), utc(r["return_departure_at"]), utc(r["return_arrival_at"])
            b_min = int((b_arr - b_dep).total_seconds() // 60)
            o_min = r["duration_minutes"] - b_min
            b_time = f"{b_dep + there:%H:%M}"
            # 오는 편: 같은 시각에 뜨는 편이 모두 같은 항공사일 때만 그 편으로 봄
            same = [l for l in backs if l.dep_time == b_time]
            if o_min <= 0 or {airline_code(l) for l in same} != {code}:
                continue
            out = Leg(origin, dest, f"{dep + here:%Y-%m-%d}", f"{dep + here:%H:%M}",
                      f"{dep + timedelta(minutes=o_min) + there:%H:%M}", o_min, seen.airline, seen.flight_no, 0)
            back = Leg(dest, origin, f"{b_dep + there:%Y-%m-%d}", b_time, f"{b_arr + here:%H:%M}", b_min,
                       same[0].airline, same[0].flight_no, 0)
            found.append(RoundTrip(out, back, round(r["price"] * rate / 100) * 100, source="aviaseek",
                                   url=data["view_all_url"]))
        except (KeyError, ValueError, TypeError):
            continue
    return found


def usd_rate(options: dict, pax: dict, cap: int, ask=kiwi.query, tries: int = 6, wait: float = 1.0) -> float | None:
    """Kiwi.com 이 같은 항공편에 매긴 원화/달러 가격의 비율."""
    if not options:
        return None
    (o, d, dep, ret), rts = max(options.items(), key=lambda kv: len(kv[1]))
    krw = {(r.out.flight_no, r.back.flight_no): r.total for r in rts}
    trip = Trip("", date.fromisoformat(dep), date.fromisoformat(ret), 0)
    for i in range(tries):
        try:
            usd = [r for r in map(kiwi.to_round_trip, ask(o, [d], trip, pax, cap, currency="USD")) if r]
            ratios = [krw[k] / r.total for r in usd if (k := (r.out.flight_no, r.back.flight_no)) in krw and r.total]
            rate = median(ratios) if ratios else None
            return rate if rate and 900 < rate < 2500 else None  # 엉뚱한 값이면 쓰지 않음
        except kiwi.KiwiError:
            time.sleep(wait * (i + 1))
    return None


def pick(prices: dict, asked: dict, n: int, due: list[str] = ()) -> list[str]:
    """물어볼 조합: 물어본 지 오래된 순, 같으면 Kiwi.com 가격이 싼 순.

    due 는 먼저 물을 조합(site.stale: 목록에 있는 이 출처의 가격 중 곧 오래된 가격이 될 것)이다.
    그것만 묻다가 새 후보를 못 보는 일이 없게 n 의 2/3 까지만 앞에 두고, 나머지는 차례대로 묻는다.
    """
    first = list(due)[:n - n // 3]
    rest = sorted((k for k in prices if k not in first), key=lambda k: (asked.get(k, ""), prices[k], k))
    return (first + rest)[:n]


def check(keys: list[str], jobs: dict, pax: dict, known: dict, rate: float, deadline: float, ask=query,
          max_fail: int = 3, failed: list | None = None) -> tuple[dict, str]:
    """{키: [RoundTrip]} 와 마지막 오류. 한도를 넘었거나 연달아 실패하면 그만둔다.

    failed 를 주면 조회에 실패한 키를 담는다 (한도 초과는 그 조합 탓이 아니라 담지 않는다).
    부르는 쪽이 이것도 물어본 것으로 적어야, 늘 실패하는 조합이 매번 맨 앞에 와서 다른 조합을 막지 않는다.
    """
    results, error, streak = {}, "", 0
    for k in keys:
        if streak >= max_fail or time.time() > deadline:
            break
        o, d, t = jobs[k]
        try:
            results[k] = to_round_trips(ask(o, d, t.depart.isoformat(), t.ret.isoformat(), pax), o, d, known, rate)
            streak = 0
        except QuotaError as e:
            return results, str(e)
        except AviaError as e:
            error, streak = str(e), streak + 1
            if failed is not None:
                failed.append(k)
    return results, error
