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
