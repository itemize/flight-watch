"""GitHub Pages(docs/)에 올릴 데이터 파일.

docs/index.html 이 docs/data/*.json 을 읽어 항공권·특가 소식 목록을 보여준다.
"""

import json
from datetime import datetime
from pathlib import Path

from .match import Deal, stay_hours

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "docs" / "data"


def _leg(l) -> dict:
    return {"date": l.date, "dep": l.dep_time, "arr": l.arr_time, "duration": l.duration,
            "airline": l.airline, "flight_no": l.flight_no, "price": l.price}


def deal_dict(d: Deal, origin_name: str, city: str, url: str, new: bool) -> dict:
    return {"origin": d.origin, "origin_name": origin_name, "dest": d.dest, "city": city, "japan": d.japan,
            "trip": d.trip.name, "depart": d.trip.depart.isoformat(), "ret": d.trip.ret.isoformat(),
            "total": d.total, "url": url, "new": new, "out": _leg(d.out), "back": _leg(d.back)}


def _write(name: str, data: dict, data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def deal_id(d: dict) -> str:
    return f"{d['origin']}-{d['dest']}-{d['depart']}-{d['ret']}"


def merge_deals(previous: list[dict], deals: list[dict], searched: set[str], today: str, end_date: str,
                budget: int, min_stay: float = 0) -> list[dict]:
    """이번에 검색한 일정은 새 결과로 바꾸고, 검색하지 않은 일정은 이전 결과를 유지.

    shards 로 노선을 나눠 검색하거나 --dest 등으로 일부만 검색해도 목록 전체가 유지된다.
    지난 출발일·종료일 이후 일정, 예산을 넘거나 현지 체류가 min_stay 시간보다 짧은 이전 결과는 뺀다.
    """
    kept = [dict(d, new=False) for d in previous
            if deal_id(d) not in searched and today <= d["depart"] and d["ret"] <= end_date and d["total"] <= budget
            and (not min_stay or stay_hours(d["out"]["date"], d["out"]["dep"], d["out"]["arr"], d["back"]["date"], d["back"]["dep"]) >= min_stay)]
    return deals + kept


def write_deals(deals: list[dict], searched: set[str], now: datetime, budget: int, passengers: dict,
                end_date: str, partial: bool, min_stay: float = 0, data_dir: Path = DATA_DIR) -> None:
    path = data_dir / "deals.json"
    previous = json.loads(path.read_text(encoding="utf-8"))["deals"] if path.exists() else []
    merged = merge_deals(previous, deals, searched, now.date().isoformat(), end_date, budget, min_stay)
    _write("deals.json", {"updated": now.isoformat(timespec="minutes"), "budget": budget,
                          "passengers": passengers, "end_date": end_date, "partial": partial, "min_stay_hours": min_stay,
                          "deals": merged}, data_dir)


def write_sales(groups: list[list[dict]], now: datetime, highlight: list[str], data_dir: Path = DATA_DIR) -> None:
    out = [{"airline": g[0]["airline"], "star": any(h in v["title"] for v in g for h in highlight),
            "items": [{k: v.get(k) for k in ("date", "title", "link", "notified")} for v in g]}
           for g in groups]
    _write("sales.json", {"updated": now.isoformat(timespec="minutes"), "groups": out}, data_dir)
