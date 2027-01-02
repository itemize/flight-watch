"""(노선, 일정) 조합의 키와, 조합별 기록 파일 읽고 쓰기.

state/ 의 candidates.json(Kiwi.com 후보 가격), google.json·aviaseek.json·naver.json(물어본 시각), google_deals.json(구글 가격)이
모두 {키: 값} 모양이고 키는 "출발-도착-가는날-오는날" 이다.
"""

import json
from datetime import date
from pathlib import Path


def key(origin: str, dest: str, depart: date, ret: date) -> str:
    return f"{origin}-{dest}-{depart.isoformat()}-{ret.isoformat()}"


def load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
