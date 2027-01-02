import json
from datetime import date, datetime, timedelta

import pytest

from flightwatch import kiwi
from flightwatch.dates import Trip

NOW = datetime(2026, 12, 22, 12, 0)


def body(**data):
    return json.dumps({"result": {"content": [{"text": json.dumps(data)}]}}).encode()


def itin(o, d, dep, ret, price):
    leg = lambda a, b, day: {"segments": [{"from": a, "to": b}], "departureTime": f"{day}T09:00:00"}
    return {"price": price, "outbound": leg(o, d, dep), "inbound": leg(d, o, ret)}


def trips(n):
    first = date(2027, 1, 2)
    return [Trip("1박2일", first + timedelta(7 * i), first + timedelta(7 * i + 1), 0) for i in range(n)]


def test_decode_tells_error_from_empty():
    assert kiwi.decode(body(itineraries=[], error=None))["itineraries"] == []
    assert kiwi.decode(b"event: message\ndata: " + body(itineraries=[1], error=None))["itineraries"] == [1]
    with pytest.raises(kiwi.KiwiError):
        kiwi.decode(body(itineraries=[], error="Something went wrong."))
    with pytest.raises(kiwi.KiwiError):
        kiwi.decode(b"<html>")


def test_sweep_splits_full_pages_and_keeps_cheapest():
    def ask(o, dests, t, pax, cap):
        rows = [itin(o, d, str(t.depart), str(t.ret), 100 + i) for d in dests for i in range(9)]
        return rows[:kiwi.PAGE]
    sw = kiwi.sweep([("ICN", "KIX"), ("ICN", "FUK")], trips(2), {}, 1000, ask=ask)
    assert len(sw.prices) == 4 and set(sw.prices.values()) == {100}
    assert sw.failed == 0 and sw.total == 6


def test_sweep_retries_then_counts_failure():
    seen = []

    def ask(o, dests, t, pax, cap):
        seen.append(o)
        if o == "CJJ" or seen.count("ICN") < 2:
            raise kiwi.KiwiError("x")
        return [itin(o, "KIX", "2027-01-02", "2027-01-03", 5)]
    sw = kiwi.sweep([("ICN", "KIX"), ("CJJ", "KIX")], trips(1), {}, 1000, tries=3, wait=0, workers=1, ask=ask)
    assert sw.prices == {("ICN", "KIX", "2027-01-02", "2027-01-03"): 5}
    assert (sw.total, sw.failed, sw.calls) == (2, 1, 5)


def test_running_out_of_time_is_not_counted_as_failure():
    from flightwatch import health
    trips = [Trip("t", date(2027, 1, 2) + timedelta(days=7 * i), date(2027, 1, 3) + timedelta(days=7 * i), 0) for i in range(10)]
    sw = kiwi.sweep([("ICN", "KIX")], trips, {}, 10**6, deadline=1, ask=lambda *a: [])  # 시작하기도 전에 시간이 다 됨
    assert (sw.total, sw.failed, sw.skipped, sw.calls, len(sw.missed)) == (10, 0, 10, 0, 10)  # 이전 Kiwi 가격을 지우지 않게 missed 에는 넣는다

    def broken(*a):
        raise kiwi.KiwiError("x")
    sw = kiwi.sweep([("ICN", "KIX")], trips, {}, 10**6, tries=1, ask=broken)
    assert (sw.failed, sw.skipped) == (10, 0)

    # 절반 넘게 못 봤으면 어느 쪽이든 결과를 믿지 않되, 이유는 구분해서 알린다
    assert "시간이 모자라" in health.problem(ok=100, fail=10, legs_found=300, skipped=200)
    assert health.problem(ok=100, fail=200, legs_found=300, skipped=10).startswith("조회 310건 중 200건 실패")
    assert health.problem(ok=200, fail=10, legs_found=300, skipped=80) is None  # 절반 넘게 봤으면 쓴다


def test_sweep_reports_progress():
    lines = []
    kiwi.sweep([("ICN", "KIX")], trips(20), {}, 1000, ask=lambda *a: [], report=lines.append)
    assert len(lines) == 10 and lines[-1].startswith("Kiwi.com 훑기 20/20묶음 (100%) | 실패 0개 | 후보 0개")
