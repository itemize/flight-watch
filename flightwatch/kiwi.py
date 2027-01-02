"""Kiwi.com 공개 MCP 서버로 전체 노선×주말을 빠르게 훑어 후보를 고르기.

일정마다 목적지 몇 개를 한 번에 물어 최저가를 받는다 (기간을 넓게 물으면 결과가 많이 빠진다). 응답은 15건까지라, 꽉 차면 목적지를 반으로 나눠 다시 묻는다.
여기서 받은 항공편(options)으로 목록을 만들고, 구글·AviaSeek 에서 더 싼 가격을 찾으면 그쪽을 쓴다.
다른 곳보다 조금 비싸게 나오는 편이라 예산보다 여유를 두고 후보(prices)를 고른다.
"""

import json
import random
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import requests

from .google import Leg
from .match import RoundTrip

URL = "https://mcp.kiwi.com"
HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
PAGE = 15  # 응답 최대 건수
AIRLINES = {  # Kiwi.com 은 영어 이름을 줘서 한글 이름으로 바꿈
    "KE": "대한항공", "OZ": "아시아나항공", "7C": "제주항공", "LJ": "진에어", "TW": "티웨이항공", "ZE": "이스타항공",
    "RS": "에어서울", "BX": "에어부산", "RF": "에어로케이", "WE": "파라타항공", "YP": "에어프레미아",
    "MM": "피치항공", "ZG": "집에어", "JL": "일본항공", "NH": "전일본공수", "IT": "타이거에어 타이완", "TR": "스쿠트항공",
    "CI": "중화항공", "BR": "에바항공", "CX": "캐세이퍼시픽", "HX": "홍콩항공", "UO": "홍콩익스프레스", "NX": "에어마카오",
    "MU": "중국동방항공", "CZ": "중국남방항공", "CA": "중국국제항공", "SC": "산동항공", "QW": "칭다오항공",
    "FM": "상하이항공", "9C": "춘추 항공", "ZH": "선전항공", "MF": "샤먼항공", "HU": "하이난항공", "3U": "쓰촨항공",
    "GS": "톈진항공", "DR": "루이리항공", "GJ": "룽에어", "OM": "미아트 몽골항공", "M0": "에어로몽골리아",
    "VN": "베트남항공", "VJ": "비엣젯항공", "9G": "선푸꾸옥항공", "TG": "타이항공", "VZ": "타이 비엣젯항공",
    "PR": "필리핀항공", "5J": "세부퍼시픽", "AK": "에어아시아", "MH": "말레이시아항공", "OD": "바틱에어 말레이시아",
    "SQ": "싱가포르항공", "QV": "라오항공", "BI": "로열브루나이항공", "GA": "가루다 인도네시아", "8M": "미얀마국제항공",
    "ZA": "스카이앙코르항공",
}


class KiwiError(Exception):
    pass


@dataclass
class Sweep:
    prices: dict = field(default_factory=dict)  # {(출발, 도착, 가는 날, 오는 날): 최저가}
    options: dict = field(default_factory=dict)  # {같은 키: [RoundTrip, ...]}
    missed: set = field(default_factory=set)     # 답을 못 받은 키
    calls: int = 0
    failed: int = 0   # 끝내 답을 못 받은 묶음 수 (오류)
    skipped: int = 0  # 시간이 다 돼서 묻지 못했거나 다시 묻기를 그만둔 묶음 수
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


def query(origin, dests, trip, pax, cap, currency="KRW") -> list[dict]:
    day, nights = trip.depart.strftime("%d/%m/%Y"), (trip.ret - trip.depart).days
    args = {
        "flyFrom": origin, "flyTo": ",".join(dests), "departureDate": day, "departureDateTo": day,
        "nights_in_dst_from": nights, "nights_in_dst_to": nights,
        "adults": pax.get("adults", 1), "children": pax.get("children", 0),
        "currency": currency, "max_sector_stopovers": 0, "price_to": cap,
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search-flight", "arguments": args}}
    try:
        r = requests.post(URL, json=body, headers=HEADERS, timeout=60)
        r.raise_for_status()
    except requests.RequestException as e:
        raise KiwiError(str(e)) from e
    return decode(r.content).get("itineraries", [])


def _leg(seg: dict) -> Leg:
    day, dep = seg["departureTime"].split("T")
    return Leg(seg["from"], seg["to"], day, dep[:5], seg["arrivalTime"].split("T")[1][:5], seg["durationSeconds"] // 60,
               AIRLINES.get(seg["carrier"], seg["carrierName"]), seg["flightNumber"], 0)


def to_round_trip(it: dict) -> RoundTrip | None:
    """검색 결과 하나를 RoundTrip 으로. 직항 왕복이 아니거나 정보가 모자라면 None."""
    try:
        (out,), (back,) = it["outbound"]["segments"], it["inbound"]["segments"]
        return RoundTrip(_leg(out), _leg(back), round(it["price"]), source="kiwi", url=it["bookingUrl"])
    except (KeyError, ValueError, TypeError):
        return None


def sweep(routes, trips, pax, cap, group=5, workers=2, tries=6, wait=1.0, deadline=None, ask=query, report=None) -> Sweep:
    """모든 노선×일정에서 cap 이하인 왕복 직항 최저가를 모은다. report(글) 를 주면 10% 마다 진행 상황을 알린다."""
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
            if deadline and time.time() > deadline:  # 고장이 아니라 시간이 모자란 것
                out.skipped += 1
            else:
                out.failed += 1
            out.missed.update((o, d, str(trip.depart), str(trip.ret)) for d in dests)
            return []
        if len(its) >= PAGE and len(dests) > 1:
            m = len(dests) // 2
            its = its + run(o, dests[:m], trip) + run(o, dests[m:], trip)
        return its

    jobs = [(o, ds[i:i + group], t) for t in trips
            for o, ds in dests_of.items() for i in range(0, len(ds), group)]
    random.shuffle(jobs)  # 시간이 모자라 못 본 묶음이 늘 같은 날짜로 몰리지 않게
    t0, step = time.time(), max(1, len(jobs) // 10)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for n, ((o, _, t), its) in enumerate(zip(jobs, pool.map(lambda j: run(*j), jobs)), 1):
            if report and (n % step == 0 or n == len(jobs)):
                report(f"Kiwi.com 훑기 {n}/{len(jobs)}묶음 ({100 * n // len(jobs)}%) | 실패 {out.failed}개 | "
                       f"후보 {len(out.prices)}개 | {time.time() - t0:.0f}초")
            for it in its:
                dest = it["outbound"]["segments"][-1]["to"]
                if it["inbound"]["segments"][0]["from"] != dest or it["inbound"]["segments"][-1]["to"] != o:
                    continue  # 목적지를 묶어 물으면 상하이로 가서 타이베이에서 돌아오는 여정도 섞여 옴
                k = (o, dest, str(t.depart), str(t.ret))
                out.prices[k] = min(it["price"], out.prices.get(k, float("inf")))
                rt = to_round_trip(it)
                # 밤에 떠나 다음 날 도착하면 Kiwi.com 은 숙박을 도착일부터 세서 돌아오는 날이 하루 밀림
                if rt and (rt.out.date, rt.back.date) == k[2:]:
                    out.options.setdefault(k, []).append(rt)
    return out
