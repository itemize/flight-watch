"""실행마다 조회할 (노선, 일정) 조합 고르기.

네이버 항공권은 GitHub Actions에서 실행 한 번에 50건까지만 답한다.
그래서 실행마다 정해진 건수만 조회하고, 다음 기준으로 우선순위를 정한다.

- 한 번도 조회하지 않은 조합이 가장 먼저
- 그다음은 마지막 조회 후 오래된 것부터
- 마지막 최저가가 예산에서 멀수록, 3인 직항이 없었던 조합일수록 덜 자주 (가중치를 낮춤)

Kiwi.com 훑기(kiwi.py)가 되면 그 후보를 먼저 확인하고(pick_candidates), 위 순서는 남는 몫에만 쓴다.
기록은 state/searched.json 에 {키: {"at": 시각, "total": 최저가 또는 null, "kiwi": 확인 때 Kiwi.com 가격}} 로 저장한다.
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


def moved(before: int | None, after: int | None, ratio: float = 0.03) -> bool:
    """Kiwi.com 가격이 의미 있게 바뀌었는지 (환율 등으로 늘 조금씩 흔들려서 작은 차이는 무시)."""
    if before is None or after is None:
        return before != after
    return abs(after - before) > before * ratio


def pick_candidates(prices: dict, history: dict, now: datetime, budget: int, n: int, recheck_hours: float) -> list[str]:
    """네이버로 확인할 조합 (n개까지). prices 는 {키: Kiwi.com 최저가}.

    - 처음 보는 후보: 싼 순서로 몫의 2/3 까지 먼저
    - 다시 볼 조합: 확인한 지 오래된 순서. Kiwi.com 가격이 바뀌었거나, 예산 안 조합은 recheck_hours,
      나머지 후보는 그 두 배가 지났을 때만
    한쪽이 모자라면 남는 몫은 다른 쪽이 쓴다.
    """
    live = {k for k, e in history.items() if e.get("total") is not None and e["total"] <= budget}
    new = sorted((k for k in prices if k not in history), key=lambda k: (prices[k], k))
    again = []
    for k in (set(prices) | live) & set(history):
        e = history[k]
        hours = (now - datetime.fromisoformat(e["at"])).total_seconds() / 3600
        if moved(e.get("kiwi"), prices.get(k)) or hours >= recheck_hours * (1 if k in live else 2):
            again.append(k)
    again.sort(key=lambda k: (history[k]["at"], k))
    n_new = max(n * 2 // 3, n - len(again))
    picked = new[:n_new]
    return picked + again[: n - len(picked)]


def record(history: dict, k: str, now: datetime, best_total: int | None, kiwi: int | None = None) -> None:
    history[k] = {"at": now.isoformat(timespec="minutes"), "total": best_total}
    if kiwi is not None:
        history[k]["kiwi"] = kiwi


def prune(history: dict, keys: set[str]) -> dict:
    """지금 검색 대상이 아닌 조합(지난 날짜, 설정에서 빠진 노선)은 지운다."""
    return {k: v for k, v in history.items() if k in keys}
