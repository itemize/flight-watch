import json
from datetime import date

from flightwatch.dates import Trip, weekend_trips
from flightwatch.google import Leg, parse_html
from flightwatch.match import RoundTrip, best_round_trip, sort_deals
from flightwatch import state as st

TRIPS = [
    {"name": "1박2일", "depart_weekday": "sat", "nights": 1},
    {"name": "금~일", "depart_weekday": "fri", "nights": 2, "min_depart_hour": 18},
    {"name": "토~월", "depart_weekday": "sat", "nights": 2},
]


def leg(price, dep="10:00", dur=110, date_="2026-11-21", fno="7C1"):
    return Leg("ICN", "KIX", date_, dep, "12:00", dur, "제주항공", fno, price)


def rt(total, out_dep="10:00", dur=110, out_fno="7C1", back_fno="7C2", back_dep="18:00"):
    """왕복 조합 하나 (편도 가격은 따로 없다)."""
    return RoundTrip(leg(0, out_dep, dur, fno=out_fno), leg(0, back_dep, date_="2026-11-22", fno=back_fno), total)


def test_weekend_trips_range():
    trips = weekend_trips(date(2026, 10, 18), date(2026, 12, 31), TRIPS)  # 일요일
    assert trips[0] == Trip("금~일", date(2026, 10, 23), date(2026, 10, 25), 18)
    sat = [t for t in trips if t.name == "1박2일"]
    assert sat[0] == Trip("1박2일", date(2026, 10, 24), date(2026, 10, 25), 0) and len(sat) == 10
    mon = [t for t in trips if t.name == "토~월"]
    assert all(t.ret.weekday() == 0 for t in mon) and mon[-1].ret == date(2026, 12, 28) and len(mon) == 10
    assert len(trips) == 30
    # 오늘이 토요일이면 오늘 출발도 포함
    assert weekend_trips(date(2026, 10, 17), date(2026, 10, 19), TRIPS)[0].depart == date(2026, 10, 17)


def test_weekend_trips_after_end():
    assert weekend_trips(date(2027, 1, 1), date(2026, 12, 31), TRIPS) == []


def test_best_round_trip_filters():
    t = Trip("2박3일", date(2026, 11, 20), date(2026, 11, 22), 18)
    options = [rt(500_000, out_dep="09:00"),            # 출발이 너무 이름 (18시 이후만)
               rt(700_000, out_dep="19:00"),
               rt(600_000, out_dep="20:00", dur=300)]   # 비행시간 초과
    d = best_round_trip(t, "ICN", "KIX", options, 1_000_000, 240, True)
    assert (d.out.dep_time, d.total, d.key) == ("19:00", 700_000, "ICN-KIX-2026-11-20-2026-11-22")
    assert best_round_trip(t, "ICN", "KIX", options, 600_000, 240, True) is None  # 예산 초과
    assert best_round_trip(t, "ICN", "KIX", [], 10**7, 240, True) is None


def test_best_round_trip_same_airline_and_ties():
    t = Trip("1박2일", date(2026, 11, 21), date(2026, 11, 22), 0)
    options = [rt(550_000, out_fno="7C1", back_fno="RS5"), rt(800_000, out_fno="MM2", back_fno="MM4")]
    mixed = best_round_trip(t, "ICN", "KIX", options, 10**7, 240, True)
    assert (mixed.out.flight_no, mixed.back.flight_no) == ("7C1", "RS5")
    same = best_round_trip(t, "ICN", "KIX", options, 10**7, 240, True, same_airline=True)
    assert (same.out.flight_no, same.back.flight_no, same.total) == ("MM2", "MM4", 800_000)
    assert best_round_trip(t, "ICN", "KIX", options[:1], 10**7, 240, True, same_airline=True) is None
    # 값이 같으면 일찍 가고 늦게 오는 편
    tied = [rt(500_000, out_dep="11:00", back_dep="20:00"), rt(500_000, out_dep="08:00", back_dep="15:00"), rt(500_000, out_dep="08:00", back_dep="21:00")]
    best = best_round_trip(t, "ICN", "KIX", tied, 10**7, 240, True)
    assert (best.out.dep_time, best.back.dep_time) == ("08:00", "21:00")


def test_sort_japan_first():
    t = Trip("1박2일", date(2026, 11, 21), date(2026, 11, 22), 0)
    jp = best_round_trip(t, "ICN", "KIX", [rt(800_000)], 10**7, 240, True)
    tw = best_round_trip(t, "ICN", "TPE", [rt(200_000)], 10**7, 240, False)
    assert sort_deals([tw, jp]) == [jp, tw]


def test_state_dedup():
    t = Trip("1박2일", date(2026, 11, 21), date(2026, 11, 22), 0)
    d = best_round_trip(t, "ICN", "KIX", [rt(800_000)], 10**7, 240, True)
    state = {}
    assert st.select_new([d], state, 0.05) == [d]
    st.record(state, [d])
    assert st.select_new([d], state, 0.05) == []
    cheaper = best_round_trip(t, "ICN", "KIX", [rt(750_000)], 10**7, 240, True)
    assert st.select_new([cheaper], state, 0.05) == [cheaper]
    assert st.prune(state, date(2026, 11, 22)) == {}


def _segment(origin, dest, dep, dur, day, fno):
    s = [None] * 23
    s[3], s[6], s[8], s[10], s[11] = origin, dest, dep, [12, 0], dur
    s[20], s[21], s[22] = day, day, [fno[:2], fno[2:], None, "항공사"]
    return s


def test_parse_html_both_sections_and_missing_price():
    day = [2026, 11, 21]
    best = [[["7C", ["제주항공"], [_segment("ICN", "KIX", [9, 5], 110, day, "7C1301")]], [[None, 500000], "x"]],
            [["ZE", ["이스타"], [_segment("ICN", "KIX", [10], 110, day, "ZE611")]], [[], "x"]]]
    other = [[["MM", ["피치"], [_segment("ICN", "KIX", [None, 30], 105, day, "MM705")]], [[None, 450000], "x"]],
             [["OZ", ["아시아나"], [_segment("ICN", "NRT", [8], 60, day, "OZ1"),
                                    _segment("NRT", "KIX", [11], 60, day, "OZ2")]], [[None, 1], "x"]]]
    payload = [None, None, [best], [other]]
    html = f'<script class="ds:1">AF_initDataCallback({{key: "ds:1", data:{json.dumps(payload)}, sideChannel: {{}}}});</script>'
    legs = parse_html(html)
    assert [(l.flight_no, l.price, l.dep_time) for l in legs] == [("MM705", 450000, "00:30"), ("7C1301", 500000, "09:05")]


def test_merge_deals_keeps_unsearched():
    from flightwatch.site import merge_deals
    mk = lambda dest, dep, ret, total: {"origin": "ICN", "dest": dest, "depart": dep, "ret": ret, "total": total, "new": True}
    prev = [mk("KIX", "2026-12-19", "2026-12-20", 1), mk("NRT", "2026-12-19", "2026-12-20", 2),
            mk("FUK", "2026-12-05", "2026-12-06", 3), mk("CTS", "2027-03-06", "2027-03-07", 4),
            mk("OIT", "2026-12-19", "2026-12-20", 500)]
    now = [mk("KIX", "2026-12-19", "2026-12-20", 9)]
    searched = {"ICN-KIX-2026-12-19-2026-12-20", "ICN-OKA-2026-12-19-2026-12-20"}
    merged = merge_deals(prev, now, searched, "2026-12-12", "2027-03-01", 100)
    # KIX는 새 결과, NRT(검색 안 함)는 유지·new 해제, 지난 FUK·기간 밖 CTS·예산 넘는 OIT는 제외
    assert [(d["dest"], d["total"], d["new"]) for d in merged] == [("KIX", 9, True), ("NRT", 2, False)]


def test_format_listed():
    from flightwatch.notify import format_listed
    l = lambda no, dep: {"airline": "제주항공", "flight_no": no, "dep": dep}
    d = {"origin_name": "인천", "city": "오사카", "japan": True, "trip": "1박2일(토~일)", "depart": "2026-12-19",
         "ret": "2026-12-20", "total": 812345, "url": "https://x?a=1&b=2", "out": l("7C1", "09:05"), "back": l("7C2", "20:10")}
    assert format_listed(d) == ("🇯🇵 <b>인천 → 오사카</b> · 1박2일(토~일)\n12/19(토)~12/20(일) · <b>812,345원</b>\n"
                                "제주항공 7C1 09:05 / 7C2 20:10 · <a href=\"https://x?a=1&amp;b=2\">보기</a>")


def test_chunk_ends_with_site_link():
    from flightwatch import notify
    msgs = notify.chunk(["x" * 3000, "y" * 3000], "헤더")
    assert len(msgs) == 2
    assert notify.SITE_URL in msgs[-1] and notify.SITE_URL not in msgs[0]


def test_zero_max_duration_means_no_limit():
    t = Trip("2박3일", date(2026, 11, 20), date(2026, 11, 22), 0)
    long = [rt(800_000, dur=245)]
    assert best_round_trip(t, "ICN", "KIX", long, 10**7, 240, True) is None
    assert best_round_trip(t, "ICN", "KIX", long, 10**7, 0, True).total == 800_000
