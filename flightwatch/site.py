"""GitHub Pages(docs/)에 올릴 데이터 파일.

docs/index.html 이 docs/data/*.json 을 읽어 항공권·특가 소식 목록을 보여준다.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

from .match import Deal, departed, stay_hours

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "docs" / "data"
KEEP_HOURS = 48  # 확인한 지 이 시간이 지난 가격은 오래된 가격으로 본다 (지우지 않고 웹페이지에서 흐리게 표시)
REFRESH_HOURS = 36  # 확인한 지 이 시간이 지난 가격은 오래된 가격이 되기 전에 먼저 다시 묻는다 (검색이 5~9시간에 한 번 돌아서 여유를 둠)
RETRY_HOURS = 12    # 다시 물었는데 답을 못 받은 가격은 이 시간 동안 먼저 묻지 않는다 (늘 실패하는 조합이 앞자리를 차지하지 않게)


def _leg(l) -> dict:
    return {"date": l.date, "dep": l.dep_time, "arr": l.arr_time, "duration": l.duration,
            "airline": l.airline, "flight_no": l.flight_no}


def deal_dict(d: Deal, origin_name: str, city: str, url: str, new: bool, now: datetime | None = None) -> dict:
    return {"origin": d.origin, "origin_name": origin_name, "dest": d.dest, "city": city, "japan": d.japan,
            "trip": d.trip.name, "depart": d.trip.depart.isoformat(), "ret": d.trip.ret.isoformat(),
            "total": d.total, "url": url, "new": new, "source": d.source,
            "checked": d.at or (now.isoformat(timespec="minutes") if now else None), "out": _leg(d.out), "back": _leg(d.back)}


def _write(name: str, data: dict, data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def deal_id(d: dict) -> str:
    return f"{d['origin']}-{d['dest']}-{d['depart']}-{d['ret']}"


def recent(checked: str | None, now: datetime) -> bool:
    return bool(checked) and now - datetime.fromisoformat(checked) <= timedelta(hours=KEEP_HOURS)


def stale(deals: list[dict], source: str, asked: dict, now: datetime, jobs=None) -> list[str]:
    """목록에 있는 source 의 가격 중 다시 물을 때가 된 조합의 키, 확인한 지 오래된 순.

    물어볼 조합을 차례대로만 돌면 한 바퀴가 KEEP_HOURS 보다 길어서, 찾아 둔 가격이 다시 확인되기 전에 오래된 가격이 된다.
    asked: {키: 마지막으로 물어본 시각}. 확인한 뒤에 물어본 기록이 있으면 그때 답을 못 받은 것이다.
    jobs 를 주면 그 안에 있는 키만 (이미 지난 일정 등은 뺀다).
    """
    def age(stamp):
        try:
            return now - datetime.fromisoformat(stamp)
        except (TypeError, ValueError):
            return timedelta(days=999)
    out = []
    for d in deals:
        k = deal_id(d)
        if d.get("source") != source or (jobs is not None and k not in jobs) or age(d.get("checked")) < timedelta(hours=REFRESH_HOURS):
            continue
        if _later(asked.get(k), d.get("checked")) and age(asked[k]) < timedelta(hours=RETRY_HOURS):
            continue
        out.append((age(d.get("checked")), k))
    return [k for _, k in sorted(out, key=lambda x: (-x[0], x[1]))]


def _later(when: str | None, than: str | None) -> bool:
    try:
        return bool(when) and (not than or datetime.fromisoformat(when) > datetime.fromisoformat(than))
    except (TypeError, ValueError):
        return False


def blend(previous: list[dict], found: dict[str, int], missed: set[str], now: datetime, refreshed: set[str] = frozenset(),
          reasked: dict[str, dict[str, str]] | None = None) -> tuple[set, set]:
    """이전 목록과 이번 결과(found: {키: 가격})를 어떻게 섞을지.

    - 이전 구글·AviaSeek 가격은 매번 다시 묻지 못하므로, 이번 가격보다 비싸지 않으면 그대로 둔다.
      확인한 지 오래됐으면(KEEP_HOURS) 이번 가격으로 바꾸되, 이번에 가격이 없으면 지우지 않고 남긴다 (웹페이지가 흐리게 표시).
    - 이전 Kiwi.com 가격은 이번에 답을 못 받은 것만 남긴다 (답을 받았는데 없으면 사라진 것이므로 뺀다).
    - refreshed: 이번 결과가 구글 가격인 키. 이전 것도 구글 가격이면 이번 것으로 바꾼다
      (PC 가 목록에 바로 넣은 가격을 검색이 다시 확인하면서 알림을 보낼 수 있게).
    - reasked: {출처: {키: 그 출처가 답한 시각}}. 이전 가격을 확인한 뒤에 같은 출처가 다시 답했으면 이전 가격은 더 믿지 않는다.
      이번 가격이 있으면 그것으로 바꾸고, 없으면 사라진 것이므로 뺀다.
    돌려주는 값: (이번 결과 중 목록에 넣을 키, 이전 목록에서 뺄 키)
    """
    show, drop = set(found), set()
    for d in previous:
        k = deal_id(d)
        if d.get("source") == "kiwi":
            keep = k in missed and k not in found
        elif _later((reasked or {}).get(d.get("source"), {}).get(k), d.get("checked")):
            keep = False
        else:
            keep = k not in found or (recent(d.get("checked"), now) and found[k] >= d["total"]
                                      and not (d.get("source") == "google" and k in refreshed))
        if keep:
            show.discard(k)
        else:
            drop.add(k)
    return show, drop


def merge_deals(previous: list[dict], deals: list[dict], searched: set[str], today: str, end_date: str,
                budget: int, min_stay: float = 0) -> list[dict]:
    """이번에 검색한 일정은 새 결과로 바꾸고, 검색하지 않은 일정은 이전 결과를 유지.

    --dest 등으로 일부만 검색해도 목록 전체가 유지된다.
    지난 출발일·종료일 이후 일정, 예산을 넘거나 현지 체류가 min_stay 시간보다 짧은 이전 결과는 뺀다.
    """
    kept = [dict(d, new=False) for d in previous
            if deal_id(d) not in searched and today <= d["depart"] and d["ret"] <= end_date and d["total"] <= budget
            and (not min_stay or stay_hours(d["out"]["date"], d["out"]["dep"], d["out"]["arr"], d["back"]["date"], d["back"]["dep"]) >= min_stay)]
    return deals + kept


def load_deals(data_dir: Path = DATA_DIR) -> list[dict]:
    path = data_dir / "deals.json"
    return json.loads(path.read_text(encoding="utf-8"))["deals"] if path.exists() else []


def write_deals(deals: list[dict], searched: set[str], now: datetime, budget: int, passengers: dict,
                end_date: str, partial: bool, min_stay: float = 0, data_dir: Path = DATA_DIR) -> None:
    merged = merge_deals(load_deals(data_dir), deals, searched, now.date().isoformat(), end_date, budget, min_stay)
    merged = [d for d in merged if (d["out"]["date"], d["back"]["date"]) == (d["depart"], d["ret"])  # 날짜가 어긋난 것은 뺌
              and not departed(d["out"]["date"], d["out"]["dep"], now)]  # 오늘 출발인데 이미 떠난 편도 뺌
    _write("deals.json", {"updated": now.isoformat(timespec="minutes"), "budget": budget,
                          "passengers": passengers, "end_date": end_date, "partial": partial, "min_stay_hours": min_stay,
                          "deals": merged}, data_dir)


def write_sales(groups: list[list[dict]], now: datetime, highlight: list[str], data_dir: Path = DATA_DIR) -> None:
    out = [{"airline": g[0]["airline"], "star": any(h in v["title"] for v in g for h in highlight),
            "items": [{k: v.get(k) for k in ("date", "title", "link", "notified")} for v in g]}
           for g in groups]
    _write("sales.json", {"updated": now.isoformat(timespec="minutes"), "groups": out}, data_dir)
