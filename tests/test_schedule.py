from datetime import datetime, timedelta

from flightwatch import schedule

NOW = datetime(2026, 12, 22, 12, 0)
BUDGET = 1_000_000


def ago(hours, total):
    return {"at": (NOW - timedelta(hours=hours)).isoformat(timespec="minutes"), "total": total}


def test_never_searched_first_then_stale():
    keys = ["a", "b", "c", "d"]
    hist = {"a": ago(10, 900_000), "b": ago(30, 900_000), "d": ago(1, 900_000)}
    assert schedule.pick(keys, hist, NOW, BUDGET, 3) == ["c", "b", "a"]


def test_far_from_budget_is_searched_less_often():
    keys = ["near", "far", "none"]
    hist = {"near": ago(10, 1_050_000), "far": ago(20, 2_000_000), "none": ago(30, None)}
    # 10시간 × 1.0 > 20시간 × 0.3 > 30시간 × 0.25 (= 7.5)
    assert schedule.pick(keys, hist, NOW, BUDGET, 3) == ["near", "none", "far"]


def test_tie_keeps_date_order():
    keys = ["k1", "k2", "k3"]
    assert schedule.pick(keys, {}, NOW, BUDGET, 2) == ["k1", "k2"]


def test_record_prune_roundtrip(tmp_path):
    hist = {}
    schedule.record(hist, "a", NOW, 800_000)
    schedule.record(hist, "old", NOW, None)
    hist = schedule.prune(hist, {"a"})
    p = tmp_path / "searched.json"
    schedule.save(p, hist)
    assert schedule.load(p) == {"a": {"at": "2026-12-22T12:00", "total": 800_000}}
    assert schedule.load(tmp_path / "missing.json") == {}
