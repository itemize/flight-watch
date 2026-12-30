"""검색이 고장 났는지 판단하고, 경고를 하루 한 번만 보내도록 기록."""

import json
from datetime import datetime, timedelta
from pathlib import Path

ALERT_INTERVAL = timedelta(hours=24)


def problem(ok: int, fail: int, legs_found: int, min_queries: int = 20) -> str | None:
    """검색 결과를 믿을 수 없으면 이유를, 괜찮으면 None.

    - 조회 절반 넘게 실패: 차단이나 네트워크 문제
    - 성공한 조회가 충분히 많은데 항공편이 하나도 없음: Google 페이지 구조 변경 등
      (노선이 수십 개라 진짜로 전부 0건일 수는 없다)
    """
    total = ok + fail
    if total and fail / total > 0.5:
        return f"조회 {total}건 중 {fail}건 실패"
    if ok >= min_queries and legs_found == 0:
        return f"조회 {ok}건이 모두 항공편 0건 (Google 페이지 구조가 바뀐 듯)"
    return None


def in_fallback(path: Path) -> bool:
    """지난 실행이 네이버 대신 Kiwi.com 가격을 썼는지."""
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("mode") == "kiwi"
    except (FileNotFoundError, ValueError):
        return False


def should_alert(path: Path, now: datetime) -> bool:
    """마지막 경고 후 24시간이 지났으면 True. (Kiwi.com 으로 대신한다는 안내는 경고로 치지 않음)"""
    if in_fallback(path):
        return True
    try:
        last = datetime.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["last_alert"])
    except (FileNotFoundError, KeyError, ValueError):
        return True
    return now - last >= ALERT_INTERVAL


def mark_alerted(path: Path, now: datetime, mode: str = "broken") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"last_alert": now.isoformat(timespec="minutes"), "mode": mode}) + "\n", encoding="utf-8")


def clear(path: Path) -> None:
    """정상으로 돌아오면 기록을 지워서, 다음 고장 때 바로 경고하게."""
    path.unlink(missing_ok=True)
