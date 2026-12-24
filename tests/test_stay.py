"""현지 체류 시간이 너무 짧은 항공권 제외."""
from datetime import date
from types import SimpleNamespace

from flightwatch.dates import Trip
from flightwatch.google import Leg
from flightwatch.match import best_round_trip, stay_hours
from flightwatch.site import merge_deals


def test_stay_hours():
    # 밤에 떠나 다음날 새벽 도착 → 그날 새벽 귀국: 약 2시간
    assert round(stay_hours("2027-02-20", "23:40", "01:20", "2027-02-21", "03:30"), 2) == 2.17
    assert stay_hours("2027-01-16", "08:00", "10:00", "2027-01-17", "22:00") == 36
    # 시차 때문에 도착 시각이 조금 이른 것은 같은 날
    assert stay_hours("2027-01-16", "08:00", "07:55", "2027-01-16", "19:55") == 12


def rt(total, dep, arr, back_dep):
    leg = lambda a, b, day, d, r: Leg(a, b, day, d, r, 150, "이스타항공", "ZE1", 0)
    return SimpleNamespace(out=leg("CJJ", "PVG", "2027-02-20", dep, arr),
                           back=leg("PVG", "CJJ", "2027-02-21", back_dep, "06:00"), total=total)


def test_best_round_trip_skips_short_stay():
    trip = Trip("1박2일(토~일)", date(2027, 2, 20), date(2027, 2, 21), 0)
    short, exact, long = rt(500, "23:40", "01:20", "03:30"), rt(700, "20:00", "21:00", "09:00"), rt(800, "08:00", "09:00", "20:00")
    best = lambda options, hours: best_round_trip(trip, "CJJ", "PVG", options, 1000, 240, False, True, hours)
    assert best([short, long], 0).total == 500
    assert best([short, long], 12).total == 800   # 짧은 편은 빼고 다음으로 싼 편
    assert best([short, exact, long], 12).total == 700  # 딱 12시간은 포함
    assert best([short], 12) is None


def test_merge_deals_drops_saved_short_stay():
    mk = lambda dest, back: {"origin": "CJJ", "dest": dest, "depart": "2027-02-20", "ret": "2027-02-21", "total": 1, "new": True,
                             "out": {"date": "2027-02-20", "dep": "23:40", "arr": "01:20"}, "back": {"date": "2027-02-21", "dep": back}}
    kept = merge_deals([mk("PVG", "03:30"), mk("TPE", "20:00")], [], set(), "2027-01-01", "2027-03-01", 10, 12)
    assert [d["dest"] for d in kept] == ["TPE"]
