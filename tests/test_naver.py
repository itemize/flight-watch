from datetime import date

from flightwatch import naver
from flightwatch.dates import Trip
from flightwatch.match import best_round_trip

PAX = {"adults": 2, "children": 1}


def seg(dep, arr, day, t_dep, t_arr, code, no):
    return {"departure": {"airportCode": dep, "date": day, "time": t_dep},
            "arrival": {"airportCode": arr, "date": day, "time": t_arr},
            "marketingCarrier": {"airlineCode": code, "flightNumber": no}}


SAMPLE = {
    "status": {"isCompleted": True, "airlinesCodeMap": {"7C": "제주항공", "KE": "대한항공"}},
    "itineraries": [
        {"itineraryId": "o1", "duration": 6300, "segments": [seg("ICN", "KIX", "20270109", "0830", "1015", "7C", "1301")]},
        {"itineraryId": "o2", "duration": 6600, "segments": [seg("ICN", "KIX", "20270109", "2100", "2250", "KE", "0739")]},
        {"itineraryId": "b1", "duration": 6600, "segments": [seg("KIX", "ICN", "20270110", "1950", "2140", "7C", "1302")]},
        {"itineraryId": "x", "duration": 20000, "segments": [seg("ICN", "PVG", "20270109", "0800", "0900", "MU", "1"),
                                                             seg("PVG", "KIX", "20270109", "1100", "1400", "MU", "2")]},
    ],
    "fareMappings": [
        # 같은 항공사 왕복: 카드 할인 운임은 빼고 A01 중 최저
        {"itineraryIds": "o1-b1", "fares": [
            {"fareType": "A01", "adult": {"totalFare": 300000}, "child": {"totalFare": 250000}},
            {"fareType": "A01", "adult": {"totalFare": 310000}, "child": {"totalFare": 240000}},
            {"fareType": "A01/B01", "adult": {"totalFare": 100000}, "child": {"totalFare": 100000}}]},
        # 다른 항공사 조합, 더 쌈
        {"itineraryIds": "o2-b1", "fares": [
            {"fareType": "A01", "adult": {"totalFare": 200000}}]},  # 어린이 운임 없으면 성인 운임
        # 경유편은 제외
        {"itineraryIds": "x-b1", "fares": [{"fareType": "A01", "adult": {"totalFare": 1000}}]},
    ],
}


def test_parse():
    rts = naver.parse(SAMPLE, PAX)
    assert [r.total for r in rts] == [600000, 850000]
    cheap, same = rts
    assert cheap.out.flight_no == "KE739" and cheap.out.airline == "대한항공"
    assert same.out.flight_no == "7C1301" and same.back.flight_no == "7C1302"
    assert same.out.dep_time == "08:30" and same.back.arr_time == "21:40"
    assert same.out.date == "2027-01-09" and same.out.duration == 105


def test_last_event():
    raw = 'data: {"a": 1}\n\ndata: {"a":\ndata: 2}\n\n'
    assert naver.last_event(raw) == {"a": 2}


def test_best_round_trip():
    rts = naver.parse(SAMPLE, PAX)
    trip = Trip("1박2일(토~일)", date(2027, 1, 9), date(2027, 1, 10), 0)
    # 같은 항공사만: 제주항공 왕복
    d = best_round_trip(trip, "ICN", "KIX", rts, 1_000_000, 240, japan=True, same_airline=True)
    assert d.total == 850000 and d.out.flight_no == "7C1301"
    # 섞어도 되면 더 싼 조합
    d = best_round_trip(trip, "ICN", "KIX", rts, 1_000_000, 240, japan=True, same_airline=False)
    assert d.total == 600000
    # 예산 초과면 없음
    assert best_round_trip(trip, "ICN", "KIX", rts, 500000, 240, japan=True) is None


def test_booking_url():
    u = naver.booking_url("ICN", "KIX", "2027-01-09", "2027-01-10", PAX)
    assert u.startswith("https://flight.naver.com/flights/international/ICN-KIX-20270109/KIX-ICN-20270110?")
    assert "adult=2" in u and "child=1" in u
