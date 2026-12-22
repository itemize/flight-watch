"""Kiwi.com 공개 MCP 서버로 전체 노선×주말을 빠르게 훑어 후보를 고르기.

일정마다 목적지 몇 개를 한 번에 물어 최저가를 받는다 (기간을 넓게 물으면 결과가 많이 빠진다). 네이버보다 비싸게 나오는 편이라
(확인한 후보에서 2~20%) 예산보다 여유를 두고 후보를 고르고, 최종 가격은 네이버로 확인한다.
응답은 15건까지라, 꽉 차면 목적지를 반으로 나눠 다시 묻는다.
"""

import json
import random
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import requests

URL = "https://mcp.kiwi.com"
HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
PAGE = 15  # 응답 최대 건수


class KiwiError(Exception):
    pass


@dataclass
class Sweep:
    prices: dict = field(default_factory=dict)  # {(출발, 도착, 가는 날, 오는 날): 최저가}
    calls: int = 0
    failed: int = 0   # 끝내 답을 못 받은 묶음 수
    total: int = 0    # 답을 받아야 했던 묶음 수


def decode(content: bytes) -> dict:
    """MCP 응답(JSON 또는 SSE)에서 검색 결과를 꺼냄. 오류 응답이면 KiwiError."""
    text = content.decode("utf-8")
    try:
        if not text.lstrip().startswith("{"):
            text = [l[5:].strip() for l in text.splitlines() if l.startswith("data:")][-1]
        data = json.loads(json.loads(text)["result"]["content"][0]["text"])
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise KiwiError(f"응답 해석 실패: {text[:120]}") from e
    if data.get("error"):  # 0건과 오류를 구분 ("Something went wrong." 등)
        raise KiwiError(data["error"])
    return data


def query(origin, dests, trip, pax, cap) -> list[dict]:
    day, nights = trip.depart.strftime("%d/%m/%Y"), (trip.ret - trip.depart).days
    args = {
        "flyFrom": origin, "flyTo": ",".join(dests), "departureDate": day, "departureDateTo": day,
        "nights_in_dst_from": nights, "nights_in_dst_to": nights,
        "adults": pax.get("adults", 1), "children": pax.get("children", 0),
        "currency": "KRW", "max_sector_stopovers": 0, "price_to": cap,
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search-flight", "arguments": args}}
    try:
        r = requests.post(URL, json=body, headers=HEADERS, timeout=60)
        r.raise_for_status()
    except requests.RequestException as e:
        raise KiwiError(str(e)) from e
    return decode(r.content).get("itineraries", [])


def sweep(routes, trips, pax, cap, group=5, workers=2, tries=6, wait=1.0, deadline=None, ask=query) -> Sweep:
    """모든 노선×일정에서 cap 이하인 왕복 직항 최저가를 모은다."""
    out = Sweep()
    dests_of = defaultdict(list)
    for o, d in routes:
        dests_of[o].append(d)

    def fetch(o, dests, trip):
        """성공하면 목록, 끝내 실패하면 None. 오류는 GitHub Actions에서 잦아 간격을 늘려 가며 다시 시도."""
        for i in range(tries):
            if deadline and time.time() > deadline:
                return None
            out.calls += 1
            try:
                return ask(o, dests, trip, pax, cap)
            except KiwiError:
                if i < tries - 1:
                    time.sleep(wait * (i + 1))
        return None

    def run(o, dests, trip):
        out.total += 1
        its = fetch(o, dests, trip)
        if its is None:
            out.failed += 1
            return []
        if len(its) >= PAGE and len(dests) > 1:
            m = len(dests) // 2
            its = its + run(o, dests[:m], trip) + run(o, dests[m:], trip)
        return its

    jobs = [(o, ds[i:i + group], t) for t in trips
            for o, ds in dests_of.items() for i in range(0, len(ds), group)]
    random.shuffle(jobs)  # 시간이 모자라 못 본 묶음이 늘 같은 날짜로 몰리지 않게
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for (o, _, t), its in zip(jobs, pool.map(lambda j: run(*j), jobs)):
            for it in its:
                k = (o, it["outbound"]["segments"][-1]["to"], str(t.depart), str(t.ret))
                out.prices[k] = min(it["price"], out.prices.get(k, float("inf")))
    return out
