"""실행마다 조회할 (노선, 일정) 조합 고르기.

네이버 항공권은 GitHub Actions에서 실행 한 번에 50건까지만 답한다.
그래서 실행마다 정해진 건수만 조회하고, 다음 기준으로 우선순위를 정한다.

- 한 번도 조회하지 않은 조합이 가장 먼저
- 그다음은 마지막 조회 후 오래된 것부터
- 마지막 최저가가 예산에서 멀수록, 3인 직항이 없었던 조합일수록 덜 자주 (가중치를 낮춤)

기록은 state/searched.json 에 {키: {"at": 시각, "total": 최저가 또는 null}} 로 저장한다.
"""

import json
from datetime import date, datetime
from pathlib import Path


def key(origin: str, dest: str, depart: date, ret: date) -> str:
    return f"{origin}-{dest}-{depart.isoformat()}-{ret.isoformat()}"


def load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def save(path: Path, history: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(history, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def weight(entry: dict, budget: int) -> float:
    """우선순위 가중치: 예산에 가까웠던 조합일수록 큼."""
    total = entry.get("total")
    if total is None:
        return 0.25  # 3인 직항이 없었음 (매진 또는 노선 없음)
    ratio = total / budget
    if ratio <= 1.2:
        return 1.0
    if ratio <= 1.5:
        return 0.6
    return 0.3


def priority(entry: dict | None, now: datetime, budget: int) -> float:
    if not entry:
        return float("inf")
    hours = (now - datetime.fromisoformat(entry["at"])).total_seconds() / 3600
    return hours * weight(entry, budget)


def pick(keys: list[str], history: dict, now: datetime, budget: int, n: int) -> list[str]:
    """우선순위가 높은 n개. 같은 순위면 keys 순서(가까운 날짜 먼저)를 따른다."""
    order = {k: i for i, k in enumerate(keys)}
    ranked = sorted(keys, key=lambda k: (-priority(history.get(k), now, budget), order[k]))
    return ranked[:n]


def record(history: dict, k: str, now: datetime, best_total: int | None) -> None:
    history[k] = {"at": now.isoformat(timespec="minutes"), "total": best_total}


def prune(history: dict, keys: set[str]) -> dict:
    """지금 검색 대상이 아닌 조합(지난 날짜, 설정에서 빠진 노선)은 지운다."""
    return {k: v for k, v in history.items() if k in keys}
