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
