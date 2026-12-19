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


def test_empty_result_is_retried(monkeypatch):
    import pytest
    from flightwatch import google

    calls = []
    leg = google.Leg("ICN", "KIX", "2027-01-09", "09:00", "11:00", 120, "제주항공", "7C1", 300000)
    results = [[], [], [leg]]
    monkeypatch.setattr(google, "fetch_html", lambda q: "")
    monkeypatch.setattr(google, "parse_html", lambda h: calls.append(1) or results[len(calls) - 1])
    monkeypatch.setattr(google.time, "sleep", lambda s: None)
    assert google.search_one_way("ICN", "KIX", "2027-01-09", {"adults": 2, "children": 1}) == [leg]
    assert len(calls) == 3

    monkeypatch.setattr(google, "parse_html", lambda h: [])
    with pytest.raises(google.EmptyResult):
        google.search_one_way("ICN", "KIX", "2027-01-09", {"adults": 2, "children": 1})
