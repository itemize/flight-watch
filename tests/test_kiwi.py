import json
from datetime import date, datetime, timedelta

import pytest

from flightwatch import kiwi, schedule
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


def test_pick_candidates():
    at = lambda h: (NOW - timedelta(hours=h)).isoformat(timespec="minutes")
    hist = {
        "deal": {"at": at(1), "total": 900, "kiwi": 950},      # 예산 안, 방금 확인, 가격은 1% 흔들림 → 생략
        "deal_old": {"at": at(7), "total": 900, "kiwi": 960},  # 예산 안, 6시간 지남
        "gone": {"at": at(2), "total": 800, "kiwi": 990},      # 예산 안이었는데 Kiwi.com 에서 사라짐
        "over": {"at": at(8), "total": 1100, "kiwi": 1150},    # 예산 밖은 12시간까지 생략
        "over_old": {"at": at(13), "total": 1100, "kiwi": 1160},
        "moved": {"at": at(1), "total": 1100, "kiwi": 1190},   # 가격이 3% 넘게 바뀜
    }
    prices = {"deal": 959, "deal_old": 960, "over": 1150, "over_old": 1160, "moved": 1100, "new": 1180}
    pick = lambda n: schedule.pick_candidates(prices, hist, NOW, 1000, n, 6)
    assert pick(9) == ["new", "over_old", "deal_old", "gone", "moved"]
    assert pick(3) == ["new", "over_old", "deal_old"]


def test_new_candidates_are_not_starved_by_price_noise():
    # 후보 120개의 가격이 매번 크게 흔들려도 몇 번 안에 모두 확인한다
    prices = {f"k{i:03}": 700 + i * 4 for i in range(120)}
    hist = {}
    for run in range(6):
        now = NOW + timedelta(hours=run)
        cur = {k: round(v * (1.05 if run % 2 else 1)) for k, v in prices.items()}
        picked = schedule.pick_candidates(cur, hist, now, 1000, 30, 6)
        assert len(picked) == len(set(picked)) == 30
        for k in picked:
            schedule.record(hist, k, now, 900, cur[k])
    assert set(hist) == set(prices)
