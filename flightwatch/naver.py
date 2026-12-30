"""네이버 항공권 왕복 직항 검색 (비공식 API).

flight.naver.com 이 쓰는 검색 API를 그대로 부른다. 응답은 SSE 스트림이고,
마지막 이벤트에 전체 결과(여행사 20여 곳 운임)가 들어 있다.
성인·어린이 운임이 따로 나와서 3인 총액을 정확히 계산할 수 있다.

공식 API가 아니어서 예고 없이 바뀔 수 있다. 바뀌면 이 파일만 고치면 된다.
"""

import json
import random
import threading
import time
from dataclasses import dataclass

import requests

from .google import Leg

SEARCH_URL = "https://flight-api.naver.com/flight/international/searchFlights"
TIMEOUT_SEC = 60
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
    "Referer": "https://flight.naver.com/",
    "Origin": "https://flight.naver.com",
    "Accept": "text/event-stream",
    "Content-Type": "application/json",
}

_local = threading.local()


class FetchError(Exception):
    pass


@dataclass(frozen=True)
class RoundTrip:
    out: Leg
    back: Leg
    total: int  # 전체 인원 왕복 총액 (원)
    source: str = "naver"  # 가격을 가져온 곳: naver, kiwi, google, aviaseek
    url: str = ""  # 네이버가 아닐 때 예약 링크


def _session() -> requests.Session:
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
    return _local.s


def build_body(origin: str, dest: str, depart: str, ret: str, passengers: dict) -> dict:
    """depart/ret: YYYY-MM-DD."""
    leg = lambda a, b, day: {"departureLocationCode": a, "departureLocationType": "airport",
                             "arrivalLocationCode": b, "arrivalLocationType": "airport",
                             "departureDate": day.replace("-", "")}
    return {
        "adultCount": passengers.get("adults", 1), "childCount": passengers.get("children", 0),
        "infantCount": 0, "device": "pc", "isNonstop": True, "seatClass": "Y", "tripType": "RT",
        "openReturnDays": 0, "initialRequest": True,
        "itineraries": [leg(origin, dest, depart), leg(dest, origin, ret)],
        "flightFilter": {"filter": {"isSameDepArrAirport": True}, "limit": 100, "skip": 0,
                         "sort": {"adultMinFare": 1}},
    }


def last_event(raw: str) -> dict | None:
    """SSE 본문에서 마지막 data 이벤트(JSON)."""
    events = [e for e in raw.replace("\r\n", "\n").split("\n\n") if e.strip()]
    for e in reversed(events):
        data = "".join(l[5:].lstrip() for l in e.split("\n") if l.startswith("data:"))
        if data:
            return json.loads(data)
    return None


def _hhmm(t: str) -> str:
    t = (t or "").zfill(4)
    return f"{t[:2]}:{t[2:4]}"


def _date(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def _leg(it: dict, airlines: dict) -> Leg:
    first, last = it["segments"][0], it["segments"][-1]
    mc = first["marketingCarrier"]
    code = mc["airlineCode"]
    return Leg(
        origin=first["departure"]["airportCode"],
        dest=last["arrival"]["airportCode"],
        date=_date(first["departure"]["date"]),
        dep_time=_hhmm(first["departure"]["time"]),
        arr_time=_hhmm(last["arrival"]["time"]),
        duration=int(it.get("duration") or 0) // 60,
        airline=airlines.get(code, code),
        flight_no=f"{code}{str(mc['flightNumber']).lstrip('0')}",
        price=0,
    )


def _total(fare: dict, passengers: dict) -> int | None:
    adult = (fare.get("adult") or {}).get("totalFare") or 0
    child = (fare.get("child") or {}).get("totalFare") or adult  # 어린이 운임이 없으면 성인 운임으로
    if not adult:
        return None
    return adult * passengers.get("adults", 1) + child * passengers.get("children", 0)


def parse(data: dict, passengers: dict) -> list[RoundTrip]:
    """검색 결과 → 왕복 조합 목록 (조합마다 가장 싼 운임, 직항만)."""
    st = data.get("status") or {}
    airlines = st.get("airlinesCodeMap") or {}
    its = {i["itineraryId"]: i for i in data.get("itineraries") or []}
    out = []
    for fm in data.get("fareMappings") or []:
        ids = fm.get("itineraryIds", "").split("-")
        if len(ids) != 2 or not all(i in its for i in ids):
            continue
        go, back = its[ids[0]], its[ids[1]]
        if len(go["segments"]) != 1 or len(back["segments"]) != 1:
            continue
        # 'A01' = 모든 결제수단 운임. 'A01/Bxx' 같은 특정 카드 할인 운임은 뺀다
        totals = [t for f in fm.get("fares") or [] if f.get("fareType") == "A01"
                  if (t := _total(f, passengers))]
        if not totals:
            continue
        total = min(totals)
        out.append(RoundTrip(_leg(go, airlines), _leg(back, airlines), total))
    return sorted(out, key=lambda r: r.total)


def search_round_trip(origin: str, dest: str, depart: str, ret: str, passengers: dict,
                      retries: int = 2, delay: float = 1.0) -> list[RoundTrip]:
    """왕복 직항 검색. 노선에 직항이 없으면 빈 목록."""
    body = build_body(origin, dest, depart, ret, passengers)
    last: Exception | None = None
    for attempt in range(retries):
        try:
            time.sleep(delay * random.uniform(0.5, 1.5))
            r = _session().post(SEARCH_URL, json=body, headers=HEADERS, timeout=TIMEOUT_SEC)
            if r.status_code == 429:
                raise FetchError("요청이 너무 많음 (429)")
            r.raise_for_status()
            data = last_event(r.content.decode("utf-8"))
            if data is None:
                raise FetchError("응답에 결과가 없음")
            if not (data.get("status") or {}).get("isCompleted"):
                raise FetchError("검색이 끝나지 않음")
            return parse(data, passengers)
        except Exception as e:
            last = e
            if attempt < retries - 1:
                time.sleep(3 * (attempt + 1))
    raise FetchError(f"{origin}->{dest} {depart}~{ret}: {last}")


def booking_url(origin: str, dest: str, depart: str, ret: str, passengers: dict) -> str:
    d, r = depart.replace("-", ""), ret.replace("-", "")
    return (f"https://flight.naver.com/flights/international/{origin}-{dest}-{d}/{dest}-{origin}-{r}"
            f"?adult={passengers.get('adults', 1)}&child={passengers.get('children', 0)}"
            f"&isDirect=true&fareType=Y")
