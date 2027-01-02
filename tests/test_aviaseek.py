import json
from datetime import date, datetime, timedelta

import pytest

from flightwatch import aviaseek as av
from flightwatch.dates import Trip
from flightwatch.google import Leg
from flightwatch.match import RoundTrip

NOW = datetime(2026, 12, 31, 9, 0)
OUT = Leg("ICN", "DLC", "2027-01-16", "17:30", "17:50", 80, "중국남방항공", "CZ696", 0)
BACK = Leg("DLC", "ICN", "2027-01-18", "08:00", "10:20", 80, "중국남방항공", "CZ685", 0)


def row(**kw):
    return {"airline_code": "CZ", "flight_number": "696", "origin": "ICN", "destination": "ICN", "transfers": 0,
            "departure_at": "2027-01-23T08:30:00.000Z", "return_departure_at": "2027-01-25T00:00:00.000Z",
            "return_arrival_at": "2027-01-25T01:20:00.000Z", "duration_minutes": 160, "price": 511, "currency": "USD", **kw}


def convert(rows, legs=(OUT, BACK)):
    known = av.known_flights({"k": [RoundTrip(OUT, BACK, 1)]}, [])
    for l in legs:
        known[(l.origin, l.dest)].add(l)
    return av.to_round_trips({"results": rows, "view_all_url": "https://aviaseek.com/s"}, "ICN", "DLC", known, 1340)


def test_convert_fills_local_times_and_return_flight():
    (r,) = convert([row()])
    assert (r.out.date, r.out.dep_time, r.out.arr_time, r.out.duration) == ("2027-01-23", "17:30", "17:50", 80)
    assert (r.back.date, r.back.dep_time, r.back.arr_time, r.back.flight_no) == ("2027-01-25", "08:00", "10:20", "CZ685")
    assert (r.total, r.source, r.url) == (684700, "aviaseek", "https://aviaseek.com/s")


def test_unsure_results_are_dropped():
    assert convert([row(origin="GMP"), row(destination="GMP"), row(transfers=1), row(currency="EUR"), row(flight_number="1"),
                    row(return_departure_at="2027-01-24T23:00:00.000Z"), {"price": 1}]) == []
    other = Leg("DLC", "ICN", "2027-01-18", "08:00", "10:20", 80, "대한항공", "KE1", 0)  # 같은 시각에 다른 항공사도 뜸
    assert convert([row()], (OUT, BACK, other)) == []


def test_decode_errors():
    wrap = lambda x: b"event: message\ndata: " + json.dumps(x).encode()
    assert av.decode(wrap({"result": {"structuredContent": {"status": "success", "a": 1}}}))["a"] == 1
    with pytest.raises(av.QuotaError):
        av.decode(wrap({"error": {"code": -32030, "message": "daily"}}))
    with pytest.raises(av.AviaError):
        av.decode(b"<html>")


def test_query_waits_and_reads_more_pages(monkeypatch):
    pages = [{"status": "partial", "is_complete": False, "search_id": "s", "results": [0]},
             {"status": "success", "is_complete": True, "search_id": "s", "results": [1], "has_more": True, "next_offset": 100},
             {"status": "success", "is_complete": True, "search_id": "s", "results": [2], "has_more": False}]
    sent = []
    wrap = lambda x: json.dumps({"result": {"structuredContent": x}}).encode()

    class Reply:
        status_code = 200

        def __init__(self, body):
            self.content = body
    monkeypatch.setattr(av.requests, "post", lambda url, json, **kw: sent.append(json["params"]["arguments"]) or Reply(wrap(pages[len(sent) - 1])))
    assert av.query("ICN", "DLC", "2027-01-23", "2027-01-25", {"adults": 2, "children": 1}, wait=0)["results"] == [1, 2]
    assert [(a.get("search_id"), a.get("offset")) for a in sent] == [(None, None), ("s", None), ("s", 100)]


def test_pick_asks_oldest_first_then_cheapest():
    at = lambda h: (NOW - timedelta(hours=h)).isoformat(timespec="minutes")
    prices = {"a": 900, "b": 800, "c": 700, "d": 1100}
    assert av.pick(prices, {"b": at(5), "c": at(9)}, 3) == ["a", "d", "c"]  # 안 물어본 것(싼 순) → 물어본 지 오래된 것
    assert av.pick(prices, {}, 9) == ["c", "b", "a", "d"]


def test_check_stops_on_quota_and_repeated_failure():
    t = Trip("", date(2027, 1, 23), date(2027, 1, 25), 0)
    jobs, calls = {k: ("ICN", "DLC", t) for k in "abcde"}, []

    def ask(error):
        def f(*a):
            calls.append(a)
            raise error("x")
        return f
    assert av.check(list(jobs), jobs, {}, {}, 1340, 9e12, ask=ask(av.QuotaError)) == ({}, "x") and len(calls) == 1
    av.check(list(jobs), jobs, {}, {}, 1340, 9e12, ask=ask(av.AviaError))
    assert len(calls) == 4


def test_usd_rate():
    leg = lambda a, b, n: {"segments": [{"from": a, "to": b, "departureTime": "2027-01-23T09:00:00", "arrivalTime": "2027-01-23T10:00:00",
                                         "durationSeconds": 3600, "carrier": "CZ", "carrierName": "x", "flightNumber": n}]}
    ask = lambda *a, currency: [{"price": 500, "bookingUrl": "u", "outbound": leg("ICN", "DLC", "CZ696"), "inbound": leg("DLC", "ICN", "CZ685")}]
    options = lambda total: {("ICN", "DLC", "2027-01-23", "2027-01-25"): [RoundTrip(OUT, BACK, total)]}
    assert av.usd_rate(options(670000), {}, 3000, ask=ask) == 1340
    assert av.usd_rate(options(5000), {}, 3000, ask=ask) is None
    assert av.usd_rate({}, {}, 3000, ask=ask) is None


def test_failing_keys_go_to_the_back_of_the_line():
    t = Trip("", date(2027, 1, 23), date(2027, 1, 25), 0)
    prices = {k: i for i, k in enumerate("abcdefgh")}  # a 가 가장 쌈
    jobs = {k: ("ICN", k, t) for k in prices}

    def ask(o, d, *a):
        if d in "abc":  # 늘 실패하는 조합 (가장 싸서 맨 앞에 옴)
            raise av.AviaError("검색이 끝나지 않음")
        return {"results": []}

    asked, order = {}, []
    for hour in (1, 2, 3):  # main.py 가 하는 대로: 성공한 것도 실패한 것도 물어본 시각을 적는다
        keys, failed = av.pick(prices, asked, 4), []
        results, _ = av.check(keys, jobs, {}, {}, 1340, 9e12, ask=ask, failed=failed)
        asked.update({k: f"2027-01-10T0{hour}:00" for k in [*results, *failed]})
        order.append(("".join(keys), "".join(results), "".join(failed)))
    # 첫 실행은 3번 연달아 실패해 멈추지만, 다음 실행부터는 다른 조합으로 넘어간다
    assert order == [("abcd", "", "abc"), ("defg", "defg", ""), ("habc", "h", "abc")]

    failed = []
    def quota(*a):
        raise av.QuotaError("x")
    av.check(["a"], jobs, {}, {}, 1340, 9e12, ask=quota, failed=failed)
    assert failed == []  # 한도 초과는 그 조합 탓이 아니라서 다음에 다시 맨 앞에서 묻는다


def test_listed_prices_are_asked_again_before_they_get_old():
    from flightwatch import site
    at = lambda h: (NOW - timedelta(hours=h)).isoformat(timespec="minutes")
    deal = lambda dest, source, h: {"origin": "ICN", "dest": dest, "depart": "2027-01-23", "ret": "2027-01-25", "source": source, "checked": at(h)}
    key = lambda dest: f"ICN-{dest}-2027-01-23-2027-01-25"
    deals = [deal("KIX", "aviaseek", 40), deal("FUK", "aviaseek", 47), deal("NRT", "aviaseek", 20),  # NRT 는 아직 여유가 있음
             deal("TPE", "google", 47), deal("OKA", "aviaseek", 45), deal("CTS", "aviaseek", 44), deal("HKG", "aviaseek", 60)]
    asked = {key("OKA"): at(3),    # 확인한 뒤에 다시 물었는데 답을 못 받음 → 한동안 앞에 두지 않는다
             key("CTS"): at(13),   # 그게 오래됐으면 다시 앞에 둔다
             key("KIX"): at(40)}
    jobs = {key(d) for d in ("KIX", "FUK", "NRT", "TPE", "OKA", "CTS")}  # HKG 는 이제 찾는 일정이 아님
    due = site.stale(deals, "aviaseek", asked, NOW, jobs)
    assert due == [key("FUK"), key("CTS"), key("KIX")]  # 확인한 지 오래된 순

    prices = {"a": 900, "b": 800, key("KIX"): 700}  # FUK, CTS 는 후보에서 빠졌어도 목록에 있으니 다시 묻는다
    assert av.pick(prices, {key("KIX"): at(40)}, 6, due) == [*due, "b", "a"]
    assert av.pick(prices, {key("KIX"): at(40)}, 3, due) == [key("FUK"), key("CTS"), "b"]  # 2/3 까지만 앞에 두고 나머지는 새 후보
