from datetime import date

from flightwatch import schedule


def test_key_and_file_roundtrip(tmp_path):
    k = schedule.key("ICN", "KIX", date(2027, 1, 30), date(2027, 2, 1))
    assert k == "ICN-KIX-2027-01-30-2027-02-01"
    p = tmp_path / "candidates.json"
    schedule.save(p, {k: 800_000})
    assert schedule.load(p) == {k: 800_000}
    assert schedule.load(tmp_path / "missing.json") == {}
