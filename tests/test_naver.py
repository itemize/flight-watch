"""네이버 항공권: 검색 답 읽기, 광고 가격 확인, 실패 처리."""
from datetime import date

from flightwatch import naver
from flightwatch.dates import Trip
from flightwatch.match import best_round_trip

TRIP = Trip("2박3일(금~일)", date(2027, 2, 19), date(2027, 2, 21), 0)
JOBS = {"ICN-KIX-2027-02-19-2027-02-21": ("ICN", "KIX", TRIP)}
PAX = {"adults": 2, "children": 1}


def journey(o, d, dep, arr, flight, airline="제주항공", stops=0, minutes=105):
    return {"departure_airport": o, "arrival_airport": d, "departure_at": dep, "arrival_at": arr,
            "duration_minutes": minutes, "stops": stops, "segments": [{"airline": airline, "flight_number": flight}]}


def item(total, out="7C1305", back="7C1306", seller="온라인투어", **kw):
    return {"id": f"id-{out}-{back}", "total_price_krw": total, "cheapest_seller": seller,
            "journeys": [journey("ICN", "KIX", "2027-02-19T09:00", "2027-02-19T10:45", out, **kw),
                         journey("KIX", "ICN", "2027-02-21T18:00", "2027-02-21T19:55", back)]}


def answer(*items):
    return {"search": {"url": "https://flight.naver.com/x"}, "itineraries": list(items)}


def choose(job, options):
    o, d, t = job
    return best_round_trip(t, o, d, options, 1_000_000, 240, japan=True, same_airline=True, min_stay=12)


def test_parse_reads_direct_round_trips():
    data = answer(item(900_000), item(800_000, stops=1), item(None, out="LJ1", back="LJ2"),
                  {"id": "x", "journeys": []})  # 경유, 가격 없음, 형식이 어긋난 항목은 건너뜀
    f, = naver.parse(data, "ICN", "KIX")
    assert (f.trip.total, f.trip.source, f.trip.url, f.firm) == (900_000, "naver", "https://flight.naver.com/x", True)
    assert (f.trip.out.date, f.trip.out.dep_time, f.trip.out.arr_time, f.trip.out.flight_no) == ("2027-02-19", "09:00", "10:45", "7C1305")
    assert (f.trip.back.origin, f.trip.back.dep_time, f.trip.back.duration) == ("KIX", "18:00", 105)
    assert naver.parse(data, "ICN", "FUK") == []  # 다른 노선의 답


def test_ad_price_is_replaced_by_the_real_one():
    """판매처가 없는 최저가(광고)는 상세 조회의 실시간 최저가로 바꾼다."""
    asked = []

    def detail(item_id):
        asked.append(item_id)
        return {"offers": [{"total_price_krw": 850_000, "ad": True}, {"total_price_krw": 881_000, "ad": False},
                           {"total_price_krw": 890_000}]}
    data = answer(item(850_000, seller=None), item(900_000, out="RS1", back="RS2"))
    results, error = naver.check(list(JOBS), JOBS, PAX, 1e12, choose, ask=lambda *a: data, detail=detail)
    assert asked == ["id-7C1305-7C1306"] and not error
    assert sorted(r.total for r in results["ICN-KIX-2027-02-19-2027-02-21"]) == [881_000, 900_000]


def test_unconfirmed_ad_price_is_not_used():
    def detail(item_id):
        raise naver.NaverError("상세 조회 실패")
    data = answer(item(850_000, seller=None), item(900_000, out="RS1", back="RS2"))
    results, _ = naver.check(list(JOBS), JOBS, PAX, 1e12, choose, ask=lambda *a: data, detail=detail)
    assert [r.total for r in results["ICN-KIX-2027-02-19-2027-02-21"]] == [900_000]


def test_ad_price_that_is_not_the_pick_is_left_alone():
    """조건에 맞는 최저가가 실시간 가격이면 상세 조회를 하지 않는다."""
    def detail(item_id):
        raise AssertionError("부르면 안 됨")
    data = answer(item(850_000), item(860_000, out="RS1", back="RS2", seller=None))
    results, _ = naver.check(list(JOBS), JOBS, PAX, 1e12, choose, ask=lambda *a: data, detail=detail)
    assert [r.total for r in results["ICN-KIX-2027-02-19-2027-02-21"]] == [850_000]


def test_check_stops_after_repeated_failures():
    jobs = {f"ICN-KIX-{i}": ("ICN", "KIX", TRIP) for i in range(5)}
    calls, failed = [], []

    def ask(*a):
        calls.append(a)
        raise naver.NaverError("응답 없음")
    results, error = naver.check(list(jobs), jobs, PAX, 1e12, choose, ask=ask, failed=failed, wait=0)
    assert (results, error, len(calls)) == ({}, "응답 없음", 6)  # 조합마다 한 번씩 다시 물음
    assert failed == ["ICN-KIX-0", "ICN-KIX-1", "ICN-KIX-2"]


def test_check_respects_deadline():
    assert naver.check(list(JOBS), JOBS, PAX, 0, choose, ask=lambda *a: 1 / 0) == ({}, "")


def test_failed_search_is_asked_once_more():
    """네이버가 가끔 내는 오류는 다시 물으면 답한다."""
    calls, failed = [], []

    def ask(*a):
        calls.append(a)
        if len(calls) == 1:
            raise naver.NaverError("500")
        return answer(item(900_000))
    results, error = naver.check(list(JOBS), JOBS, PAX, 1e12, choose, ask=ask, failed=failed, wait=0)
    assert (len(calls), error, failed) == (2, "", [])
    assert [r.total for r in results["ICN-KIX-2027-02-19-2027-02-21"]] == [900_000]


def test_progress_is_reported_every_tenth():
    jobs = {f"ICN-KIX-{i}": ("ICN", "KIX", TRIP) for i in range(20)}
    lines = []
    naver.check(list(jobs), jobs, PAX, 1e12, choose, ask=lambda *a: answer(item(900_000)), progress=lines.append)
    assert len(lines) == 10 and lines[0].startswith("네이버 확인 2/20건 (10%) | 예산 안 2건 | 실패 0건")
    assert lines[-1].startswith("네이버 확인 20/20건 (100%) | 예산 안 20건")
