"""Kiwi.com·구글·AviaSeek 가격으로 목록 만들기."""
from datetime import datetime, timedelta, timezone

from flightwatch import kiwi, site

NOW = datetime(2026, 12, 30, 20, 0, tzinfo=timezone(timedelta(hours=9)))
ago = lambda h: (NOW - timedelta(hours=h)).isoformat(timespec="minutes")


def seg(a, b, dep, arr, code="KE", name="Korean Air"):
    return {"from": a, "to": b, "departureTime": dep, "arrivalTime": arr, "durationSeconds": 5400,
            "carrier": code, "carrierName": name, "flightNumber": code + "1"}


def itin(out, back):
    return {"price": 830500.4, "bookingUrl": "https://kiwi.com/u/x", "outbound": {"segments": out}, "inbound": {"segments": back}}


def test_to_round_trip():
    out, back = seg("ICN", "KKJ", "2027-02-19T19:00:00", "2027-02-19T20:30:00"), seg("KKJ", "ICN", "2027-02-22T21:30:00", "2027-02-22T23:20:00", "XX", "New Air")
    r = kiwi.to_round_trip(itin([out], [back]))
    assert (r.total, r.url, r.out.airline, r.out.dep_time, r.out.arr_time, r.out.date, r.out.duration) == \
           (830500, "https://kiwi.com/u/x", "대한항공", "19:00", "20:30", "2027-02-19", 90)
    assert r.back.airline == "New Air"
    assert kiwi.to_round_trip(itin([out, out], [back])) is None  # 경유
    assert kiwi.to_round_trip({"price": 1}) is None


def prev(dest, total, source="aviaseek", checked=None):
    d = {"origin": "ICN", "dest": dest, "depart": "2027-02-19", "ret": "2027-02-22", "total": total, "source": source, "checked": checked}
    return d, site.deal_id(d)


def test_blend():
    fresh, k1 = prev("KKJ", 700, checked=ago(10))            # 최근에 확인한 AviaSeek, 이번 가격이 더 비쌈 → 그대로
    beaten, k2 = prev("KIX", 900, "google", ago(10))         # 이번 가격이 더 쌈 → 바꿈
    stale, k3 = prev("TAO", 600, checked=ago(60))            # 확인한 지 오래됨, 이번 가격 있음 → 바꿈
    gone, k4 = prev("DLC", 600, checked=ago(60))             # 오래됐고 이번에 가격 없음 → 지우지 않고 남김 (흐리게 표시)
    no_time, k5 = prev("TPE", 800, "")                       # 언제 확인했는지 모르는 옛 기록도 남김
    kiwi_missed, k6 = prev("HKG", 800, "kiwi", ago(5))       # 이번에 답을 못 받은 Kiwi → 유지
    kiwi_gone, k7 = prev("PVG", 800, "kiwi", ago(5))         # 이번에 사라진 Kiwi → 뺌
    found = {k1: 830, k2: 850, k3: 750, "ICN-NRT-2027-02-19-2027-02-22": 990}
    show, drop = site.blend([fresh, beaten, stale, gone, no_time, kiwi_missed, kiwi_gone], found, {k6}, NOW)
    assert show == {k2, k3, "ICN-NRT-2027-02-19-2027-02-22"}
    assert drop == {k2, k3, k7}


def test_old_prices_are_kept_with_their_check_time(tmp_path):
    leg = {"date": "2027-02-19", "dep": "10:00", "arr": "12:00"}
    old = [dict(prev(dest, 1, "kiwi", ago(h))[0], out=leg, back=dict(leg, date="2027-02-22")) for dest, h in (("KIX", 60), ("KKJ", 5))]
    site._write("deals.json", {"deals": old}, tmp_path)
    site.write_deals([], set(), NOW, 10, {}, "2027-03-01", False, data_dir=tmp_path)
    kept = site.load_deals(tmp_path)  # 오래된 가격도 지우지 않는다 (웹페이지가 확인 시각을 보고 흐리게 표시)
    assert [(d["dest"], d["checked"]) for d in kept] == [("KIX", ago(60)), ("KKJ", ago(5))]


def test_google_is_retried_and_stops_when_blocked(monkeypatch):
    from datetime import date
    from flightwatch import gcheck, google, notify
    from flightwatch.dates import Trip
    from flightwatch.match import best_round_trip
    trip = Trip("2박3일", date(2027, 2, 20), date(2027, 2, 22), 0)
    jobs = [("ICN", x, trip) for x in ("KIX", "FUK", "KKJ", "TPE", "HKG", "TAO")]
    calls = []

    def blocked(o, d, dep, ret, pax, **kw):
        calls.append(d)
        raise google.FetchError("거절")
    monkeypatch.setattr(google, "close", lambda: None)
    monkeypatch.setattr(google, "search_round_trip", blocked)
    assert gcheck.try_google(jobs, {}, 0, 9e12) == ({}, "거절") and len(calls) == gcheck.PROBE

    calls.clear()
    ok_leg = lambda a, b, day: google.Leg(a, b, day, "09:00", "11:00", 120, "진에어", "LJ1", 400000)
    def later_blocked(o, d, dep, ret, pax, **kw):
        calls.append(d)
        if len(calls) == 1:
            return [(ok_leg(o, d, dep), ok_leg(d, o, ret), 800000)]
        raise google.FetchError("거절")
    monkeypatch.setattr(google, "search_round_trip", later_blocked)  # 되다가 안 되면 PROBE 번 연달아 실패할 때까지
    results, error = gcheck.try_google(jobs, {}, 0, 9e12)
    assert len(results) == 1 and error == "거절" and len(calls) == 1 + gcheck.PROBE

    def walled(o, d, dep, ret, pax, **kw):
        calls.append(d)
        raise google.Blocked("확인 통과 못함")
    calls.clear()
    monkeypatch.setattr(google, "search_round_trip", walled)  # 접속 위치 때문에 막히면 한 번만 묻고 그만둠
    assert gcheck.try_google(jobs, {}, 0, 9e12) == ({}, "확인 통과 못함") and len(calls) == 1

    def empty(o, d, dep, ret, pax, **kw):
        raise google.EmptyResult("항공편 0건")
    monkeypatch.setattr(google, "search_round_trip", empty)  # 항공편이 없는 날은 막힌 것으로 세지 않고 끝까지 조회
    results, error = gcheck.try_google(jobs, {}, 0, 9e12)
    assert error == "항공편 0건" and list(results.values()) == [[]] * 6

    leg = lambda a, b, day, fno: google.Leg(a, b, day, "09:00", "11:00", 120, "진에어", fno, 400000)
    monkeypatch.setattr(google, "search_round_trip", lambda o, d, dep, ret, pax, **kw: [(leg(o, d, dep, "LJ1"), leg(d, o, ret, "LJ2"), 800000)])
    monkeypatch.setattr(google, "round_trip_url", lambda *a: "https://www.google.com/x")
    results, _ = gcheck.try_google(jobs, {}, 0, 9e12)
    assert len(results) == 6
    deal = best_round_trip(trip, "ICN", "KIX", results[jobs[0]], 1000000, 240, japan=True, same_airline=True, min_stay=12)
    assert (deal.total, deal.source) == (800000, "google")
    text = notify.format_deal(deal, "오사카", "인천", deal.url, None)
    assert "· Google)" in text and "Google에서 보기" in text


def test_google_parallel_asks_browser_only_for_what_fast_flights_missed(monkeypatch):
    from datetime import date
    from flightwatch import gcheck, google
    from flightwatch.dates import Trip
    trip = Trip("2박3일", date(2027, 2, 20), date(2027, 2, 22), 0)
    jobs = [("ICN", x, trip) for x in ("KIX", "FUK", "KKJ", "TPE", "HKG", "TAO")]
    leg = lambda a, b, day: google.Leg(a, b, day, "09:00", "11:00", 120, "진에어", "LJ1", 0)
    calls = []

    def search(o, d, dep, ret, pax, how=None, **kw):
        calls.append((how, d))
        if how == "fast-flights" and d in ("KIX", "FUK"):
            return [(leg(o, d, dep), leg(d, o, ret), 800000)]
        if how == "browser" and d == "KKJ":
            return [(leg(o, d, dep), leg(d, o, ret), 700000)]
        if d == "TPE":
            raise google.FetchError("거절")
        raise google.EmptyResult("항공편 0건")
    monkeypatch.setattr(google, "close", lambda: None)
    monkeypatch.setattr(google, "search_round_trip", search)
    monkeypatch.setattr(google, "round_trip_url", lambda *a: "u")
    monkeypatch.setattr(google, "_ways", lambda: ["fast-flights", "browser"])
    results, _ = gcheck.try_google(jobs, {}, 0, 9e12, workers=3)
    assert sorted(d for how, d in calls if how == "fast-flights") == sorted(j[1] for j in jobs)
    assert [d for how, d in calls if how == "browser"] == ["KKJ", "TPE", "HKG", "TAO"]  # 못 찾은 것만, 차례로
    assert {j[1]: [r.total for r in v] for j, v in results.items()} == {"KIX": [800000], "FUK": [800000], "KKJ": [700000], "HKG": [], "TAO": []}

    monkeypatch.setattr(google, "_ways", lambda: ["fast-flights"])
    calls.clear()
    gcheck.try_google(jobs, {}, 0, 9e12, workers=3)
    assert {how for how, d in calls} == {"fast-flights"} and len(calls) == 6


def test_sweep_drops_open_jaw_and_shifted_dates():
    from datetime import date
    from flightwatch.dates import Trip
    out = seg("CJJ", "PVG", "2027-01-01T23:40:00", "2027-01-02T01:20:00")
    rows = [itin([out], [seg("TPE", "CJJ", "2027-01-04T02:35:00", "2027-01-04T06:05:00")]),   # 다른 도시에서 돌아옴
            itin([out], [seg("PVG", "CJJ", "2027-01-05T03:30:00", "2027-01-05T06:00:00")]),   # 하루 밀림
            itin([out], [seg("PVG", "CJJ", "2027-01-04T03:30:00", "2027-01-04T06:00:00")])]
    sw = kiwi.sweep([("CJJ", "PVG"), ("CJJ", "TPE")], [Trip("3박4일", date(2027, 1, 1), date(2027, 1, 4), 0)], {}, 1e6, ask=lambda *a: rows)
    (options,) = sw.options.values()
    assert list(sw.options) == [("CJJ", "PVG", "2027-01-01", "2027-01-04")]
    assert {(r.back.origin, r.back.date) for r in options} == {("PVG", "2027-01-04")}


def test_google_prices_from_pc_are_used_while_fresh():
    from flightwatch import gcheck, google
    from flightwatch.match import RoundTrip
    leg = lambda a, b, day: google.Leg(a, b, day, "09:00", "11:00", 120, "진에어", "LJ1", 0)
    r = RoundTrip(leg("ICN", "KIX", "2027-02-19"), leg("KIX", "ICN", "2027-02-22"), 900000, source="google", url="https://www.google.com/x")
    store = {"new": {"at": ago(3), "options": [gcheck.to_dict(r)]}, "old": {"at": ago(20), "options": [gcheck.to_dict(r)]},
             "none": {"at": ago(1), "options": []}, "broken": {"at": ago(1)}}
    seen = gcheck.fresh(store, NOW, 12)
    from dataclasses import replace
    assert seen == {"new": [replace(r, at=ago(3))], "none": []}  # 확인한 시각이 따라온다


def test_pc_puts_google_prices_on_the_page_and_next_search_reemits_them(tmp_path):
    from datetime import date
    from flightwatch import gcheck, google
    from flightwatch.dates import Trip
    from flightwatch.match import RoundTrip
    trip = Trip("2박3일(금~일)", date(2027, 2, 19), date(2027, 2, 21), 0)
    leg = lambda a, b, day, dep: google.Leg(a, b, day, dep, "11:00", 120, "진에어", "LJ1", 0)
    rt = lambda dest, total: RoundTrip(leg("ICN", dest, "2027-02-19", "09:00"), leg(dest, "ICN", "2027-02-21", "20:00"), total, source="google", url="u")
    cfg = {"budget_krw": 1000, "max_duration_minutes": 240, "same_airline": True, "min_stay_hours": 12,
           "origins": {"ICN": {"name": "인천"}}, "airports": {"KIX": {"city": "오사카", "japan": True}}}
    row = lambda dest, total, source: dict(prev(dest, total, source, ago(5))[0], depart="2027-02-19", ret="2027-02-21")
    site._write("deals.json", {"updated": "x", "deals": [row("KIX", 900, "kiwi"), row("FUK", 700, "aviaseek"), row("TAO", 600, "google")]}, tmp_path)
    results = {("ICN", "KIX", trip): [rt("KIX", 850)],    # 더 쌈 → 바꿈
               ("ICN", "FUK", trip): [rt("FUK", 750)],    # 목록이 더 쌈 → 그대로
               ("ICN", "TAO", trip): [rt("TAO", 650)],    # 이전 구글 가격 → 새 가격으로
               ("ICN", "NRT", trip): [rt("NRT", 990)],    # 목록에 없던 조합 → 추가
               ("ICN", "TPE", trip): [rt("TPE", 1200)],   # 예산 초과
               ("ICN", "HKG", trip): []}
    assert gcheck.apply_to_page(results, cfg, NOW, tmp_path) == 3
    page = {d["dest"]: (d["total"], d["source"], d["checked"]) for d in site.load_deals(tmp_path)}
    stamp = NOW.isoformat(timespec="minutes")
    assert page == {"KIX": (850, "google", stamp), "FUK": (700, "aviaseek", ago(5)), "TAO": (650, "google", stamp), "NRT": (990, "google", stamp)}
    # 다음 검색: 구글 가격이 이번 결과에도 있으면 이전 구글 가격을 그대로 두지 않고 다시 내보낸다 (알림 대상이 되도록)
    k = "ICN-KIX-2027-02-19-2027-02-21"
    assert site.blend(site.load_deals(tmp_path), {k: 850}, set(), NOW, refreshed={k}) == ({k}, {k})
    assert site.blend(site.load_deals(tmp_path), {k: 950}, set(), NOW) == (set(), set())  # 구글 가격이 없어졌으면 이전 것 유지


def test_price_is_dropped_when_its_source_answers_again_without_it():
    gone, k1 = prev("KIX", 700, "google", ago(30))           # 그 뒤 구글(Chrome)이 다시 답했고 이번엔 가격 없음 → 뺌
    pricier, k2 = prev("FUK", 700, "google", ago(5))         # 다시 답했고 다른 곳 가격이 더 비쌈 → 그래도 바꿈
    same_check, k3 = prev("TAO", 700, "google", ago(5))      # 목록에 넣을 때의 그 확인 → 그대로
    avia_gone, k4 = prev("DLC", 700, "aviaseek", ago(100))   # AviaSeek 이 이번에 다시 답했고 가격 없음 → 뺌
    avia_unasked, k5 = prev("TPE", 700, "aviaseek", ago(100))  # 다시 묻지 못함 → 남김 (흐리게 표시)
    other, k6 = prev("HKG", 700, "aviaseek", ago(30))        # 다른 출처(구글)가 답한 것은 상관없음 → 남김
    reasked = {"google": {k1: ago(2), k2: ago(2), k3: ago(5), k6: ago(2)}, "aviaseek": {k4: ago(0)}}
    show, drop = site.blend([gone, pricier, same_check, avia_gone, avia_unasked, other], {k2: 900}, set(), NOW, reasked=reasked)
    assert (show, drop) == ({k2}, {k1, k2, k4})


def test_only_chrome_answers_count_as_full_and_failures_are_reported(monkeypatch):
    from datetime import date
    from flightwatch import gcheck, google
    from flightwatch.dates import Trip
    trip = Trip("2박3일", date(2027, 2, 20), date(2027, 2, 22), 0)
    jobs = [("ICN", x, trip) for x in ("KIX", "KKJ", "TPE", "HKG")]
    leg = lambda a, b, day: google.Leg(a, b, day, "09:00", "11:00", 120, "진에어", "LJ1", 0)

    def search(o, d, dep, ret, pax, how=None, **kw):
        if (how, d) in (("fast-flights", "KIX"), ("browser", "KKJ")):
            return [(leg(o, d, dep), leg(d, o, ret), 800000)]
        if d == "TPE":
            raise google.FetchError("거절")
        raise google.EmptyResult("항공편 0건")
    monkeypatch.setattr(google, "close", lambda: None)
    monkeypatch.setattr(google, "search_round_trip", search)
    monkeypatch.setattr(google, "round_trip_url", lambda *a: "u")
    dests = lambda box: {j[1] for j in box}

    monkeypatch.setattr(google, "_ways", lambda: ["fast-flights", "browser"])
    full, failed = set(), set()
    gcheck.try_google(jobs, {}, 0, 9e12, workers=3, full=full, failed=failed)
    assert dests(full) == {"KKJ", "HKG"}   # fast-flights 가 찾은 KIX 는 일부만 본 것
    assert dests(failed) == {"TPE"}        # 두 방법 모두 거절

    monkeypatch.setattr(google, "_ways", lambda: ["fast-flights"])  # fast-flights 만 쓰면 못 찾아도 없다고 볼 수 없다
    full, failed = set(), set()
    results, _ = gcheck.try_google(jobs, {}, 0, 9e12, workers=3, full=full, failed=failed)
    assert not full and dests(failed) == {"TPE"} and results[jobs[3]] == []

    # 저장한 기록에서는 full 로 적힌 것만 '다시 답한 것'으로 읽는다
    store = {"a": {"at": ago(1), "options": [], "full": True}, "b": {"at": ago(1), "options": [], "full": False},
             "c": {"at": ago(1), "options": []}, "d": "깨진 기록"}
    assert gcheck.full_answers(store) == {"a": ago(1)}


def test_pc_removes_google_price_that_chrome_no_longer_finds(tmp_path):
    from datetime import date
    from flightwatch import gcheck
    from flightwatch.dates import Trip
    trip = Trip("2박3일(금~일)", date(2027, 2, 19), date(2027, 2, 21), 0)
    cfg = {"budget_krw": 1000, "max_duration_minutes": 240, "origins": {"ICN": {}}, "airports": {}}
    row = lambda dest, source: dict(prev(dest, 700, source, ago(5))[0], depart="2027-02-19", ret="2027-02-21")
    site._write("deals.json", {"updated": "x", "deals": [row("KIX", "google"), row("FUK", "google"), row("TAO", "aviaseek")]}, tmp_path)
    results = {("ICN", x, trip): [] for x in ("KIX", "FUK", "TAO")}
    full = {("ICN", "KIX", trip), ("ICN", "TAO", trip)}  # FUK 는 fast-flights 로만 봄
    assert gcheck.apply_to_page(results, cfg, NOW, tmp_path, full=full) == 1
    assert [d["dest"] for d in site.load_deals(tmp_path)] == ["FUK", "TAO"]  # 구글 가격만, Chrome 이 확인한 것만 뺌


def test_departed_flights_are_not_listed(tmp_path):
    from datetime import date
    from flightwatch import gcheck, google
    from flightwatch.dates import Trip
    from flightwatch.match import RoundTrip, departed
    assert departed("2026-12-30", "19:59", NOW) and departed("2026-12-30", "20:00", NOW)  # NOW = 12/30 20:00
    assert not departed("2026-12-30", "20:01", NOW) and not departed("2026-12-31", "00:10", NOW)

    row = lambda dest, dep: dict(prev(dest, 1, "aviaseek", ago(5))[0], depart="2026-12-30", ret="2026-12-31",
                                 out={"date": "2026-12-30", "dep": dep, "arr": "23:00"}, back={"date": "2026-12-31", "dep": "20:00", "arr": "22:00"})
    site._write("deals.json", {"deals": [row("KIX", "07:20"), row("FUK", "21:30")]}, tmp_path)
    site.write_deals([], set(), NOW, 10, {}, "2027-03-01", False, data_dir=tmp_path)
    assert [d["dest"] for d in site.load_deals(tmp_path)] == ["FUK"]  # 오늘 아침에 떠난 편은 빠지고, 오늘 밤 편은 남음

    # PC 의 구글 확인도 이미 떠난 편은 목록에 넣지 않는다
    trip = Trip("1박2일", date(2026, 12, 30), date(2026, 12, 31), 0)
    leg = lambda a, b, day, dep: google.Leg(a, b, day, dep, "23:00", 120, "진에어", "LJ1", 0)
    rt = lambda dest, dep: RoundTrip(leg("ICN", dest, "2026-12-30", dep), leg(dest, "ICN", "2026-12-31", "20:00"), 5, source="google", url="u")
    cfg = {"budget_krw": 10, "max_duration_minutes": 240, "origins": {"ICN": {}}, "airports": {}}
    assert gcheck.apply_to_page({("ICN", "TAO", trip): [rt("TAO", "07:20")], ("ICN", "DLC", trip): [rt("DLC", "21:30")]}, cfg, NOW, tmp_path) == 1
    assert [d["dest"] for d in site.load_deals(tmp_path)] == ["FUK", "DLC"]
