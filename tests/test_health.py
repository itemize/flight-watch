from datetime import datetime, timedelta

from flightwatch import health


def test_problem():
    assert health.problem(ok=100, fail=5, legs_found=300) is None
    assert "실패" in health.problem(ok=10, fail=90, legs_found=3)
    assert "0건" in health.problem(ok=800, fail=20, legs_found=0)
    assert health.problem(ok=3, fail=0, legs_found=0) is None  # 몇 건만 조회하면 판단 안 함


def test_alert_once_a_day(tmp_path):
    p = tmp_path / "alert.json"
    now = datetime(2026, 12, 18, 9, 0)
    assert health.should_alert(p, now)
    health.mark_alerted(p, now)
    assert not health.should_alert(p, now + timedelta(hours=4))
    assert health.should_alert(p, now + timedelta(hours=24))
    health.clear(p)
    assert health.should_alert(p, now + timedelta(hours=1))


def test_refused_query_is_retried_but_empty_is_final(monkeypatch):
    import pytest
    from flightwatch import google

    calls = []
    leg = google.Leg("ICN", "KIX", "2027-01-09", "09:00", "11:00", 120, "제주항공", "7C1", 300000)
    answers = [google.FetchError("거절"), google.FetchError("거절"), [leg]]

    def fetch(q):
        calls.append(1)
        a = answers[len(calls) - 1]
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(google, "fetch_legs", fetch)
    monkeypatch.setattr(google.time, "sleep", lambda s: None)
    assert google.search_one_way("ICN", "KIX", "2027-01-09", {"adults": 2, "children": 1}) == [leg]
    assert len(calls) == 3

    calls.clear()
    monkeypatch.setattr(google, "fetch_legs", lambda q: calls.append(1) or [])
    with pytest.raises(google.EmptyResult):
        google.search_one_way("ICN", "KIX", "2027-01-09", {"adults": 2, "children": 1})
    assert len(calls) == 1  # 0건은 답을 받은 것이라 다시 묻지 않음


def test_parse_rpc_uses_last_complete_chunk():
    import json
    import pytest
    from flightwatch import google

    def seg(price_less=False):
        s = [None] * 23
        s[3], s[6], s[8], s[10], s[11], s[20], s[22] = "ICN", "KIX", [19, 10], [21], 110, [2027, 1, 30], ["7C", "1395", None, "제주항공"]
        return s
    chunk = lambda price, n: json.dumps([["wrb.fr", None, json.dumps([None, None, [[[["7C", ["제주항공"], [seg()]], [[None, price], "x"]]] * n], None])]])
    text = ")]}'\n\n10\n" + chunk(448200, 1) + "\n10\n" + chunk(421900, 1) + '\n5\n[["wrb.fr",null,"[null,null,null,null]"]]\n3\n[["e",4]]\n'
    legs = google.parse_rpc(text)
    assert [(l.flight_no, l.price, l.dep_time, l.arr_time) for l in legs] == [("7C1395", 421900, "19:10", "21:00")]
    assert google.parse_rpc(")]}'\n\n[[\"e\",4]]") == []
    with pytest.raises(google.FetchError):
        google.parse_rpc('[["wrb.fr",null,null,null,null,[13,null,[["type.googleapis.com/travel.frontend.flights.ErrorResponse",[]]]]]]')



def test_round_trip_asks_returns_only_for_cheap_outbounds(monkeypatch):
    from flightwatch import google

    leg = lambda a, b, day, fno, price, dur=120: google.Leg(a, b, day, "09:00", "11:00", dur, "진에어", fno, price)
    asked = []

    def fetch(q):
        asked.append(q.url())
        if len(asked) == 1:  # 가는 편 목록 (가격 = 그 편으로 갈 때 왕복 최저가)
            return [leg("ICN", "KIX", "2027-01-30", "LJ383", 900000), leg("ICN", "KIX", "2027-01-30", "XX1", 950000, dur=300),
                    leg("ICN", "KIX", "2027-01-30", "7C1395", 990000), leg("ICN", "KIX", "2027-01-30", "KE737", 1200000)]
        return [leg("KIX", "ICN", "2027-02-01", "LJ314", 900000 + len(asked)), leg("KIX", "ICN", "2027-02-02", "LJ999", 1)]  # 날짜가 다른 편은 버림
    monkeypatch.setattr(google, "fetch_legs", fetch)
    monkeypatch.setattr(google.time, "sleep", lambda s: None)
    combos = google.search_round_trip("ICN", "KIX", "2027-01-30", "2027-02-01", {"adults": 2, "children": 1},
                                      cap=1000000, ok_out=lambda l: l.duration <= 240)
    # 비행시간이 긴 XX1 과 예산을 넘는 KE737 은 오는 편을 묻지 않는다
    assert [(o.flight_no, b.flight_no, total) for o, b, total in combos] == [("LJ383", "LJ314", 900002), ("7C1395", "LJ314", 900003)]
    assert len(asked) == 3 and asked[1] != asked[0]
    # 가는 편을 고른 주소에는 편명이 들어간다
    import base64
    raw = base64.b64decode(asked[1].split("tfs=")[1].split("&")[0])
    assert b"LJ" in raw and b"383" in raw and b"LJ" not in base64.b64decode(asked[0].split("tfs=")[1].split("&")[0])
