"""가는 편 + 오는 편 조합 및 조건 필터."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from .dates import Trip
from .google import Leg


@dataclass(frozen=True)
class RoundTrip:
    """검색에서 받은 왕복 조합 하나."""
    out: Leg
    back: Leg
    total: int  # 전체 인원 왕복 총액 (원)
    source: str = ""  # 가격을 가져온 곳: kiwi, google, aviaseek
    url: str = ""  # 예약 링크
    at: str = ""  # 가격을 확인한 시각 (비어 있으면 이번 실행)


@dataclass(frozen=True)
class Deal:
    trip: Trip
    origin: str
    dest: str
    out: Leg
    back: Leg
    japan: bool
    fare: int = 0  # 왕복 운임 총액 (편도 가격을 따로 알 수 없을 때)
    source: str = ""  # 가격을 가져온 곳: kiwi, google, aviaseek
    url: str = ""  # 예약 링크
    at: str = ""  # 가격을 확인한 시각 (비어 있으면 이번 실행)

    @property
    def total(self) -> int:
        return self.fare or self.out.price + self.back.price

    @property
    def key(self) -> str:
        return f"{self.origin}-{self.dest}-{self.trip.depart}-{self.trip.ret}"


def ok_leg(leg: Leg, max_duration: int, min_depart_hour: int = 0) -> bool:
    return leg.duration <= max_duration and leg.dep_hour >= min_depart_hour


def airline_code(leg: Leg) -> str:
    """편명 앞 2자리 (예: 7C1305 → 7C). 편명이 없으면 항공사 이름."""
    return leg.flight_no[:2] if leg.flight_no else leg.airline


def best_deal(trip: Trip, origin: str, dest: str, outs: list[Leg], backs: list[Leg],
              budget: int, max_duration: int, japan: bool, same_airline: bool = False) -> Deal | None:
    """조건에 맞는 가장 싼 왕복 조합 하나 (없으면 None)."""
    outs = [l for l in outs if ok_leg(l, max_duration, trip.min_depart_hour)]
    backs = [l for l in backs if ok_leg(l, max_duration)]
    pick_out = lambda ls: min(ls, key=lambda l: (l.price, l.dep_time))
    pick_back = lambda ls: min(ls, key=lambda l: (l.price, -int(l.dep_time.replace(":", ""))))  # 같은 값이면 늦게 오는 편

    if same_airline:
        candidates = []
        for code in {airline_code(l) for l in outs} & {airline_code(l) for l in backs}:
            candidates.append(Deal(trip, origin, dest,
                                   pick_out([l for l in outs if airline_code(l) == code]),
                                   pick_back([l for l in backs if airline_code(l) == code]), japan))
        deal = min(candidates, key=lambda d: d.total, default=None)
    else:
        deal = Deal(trip, origin, dest, pick_out(outs), pick_back(backs), japan) if outs and backs else None
    return deal if deal and deal.total <= budget else None


def stay_hours(out_date: str, out_dep: str, out_arr: str, back_date: str, back_dep: str) -> float:
    """현지에 도착해서 돌아오는 비행기가 뜰 때까지의 시간 (둘 다 현지 시각).

    도착 시각이 출발보다 2시간 넘게 이르면 다음날 도착으로 본다 (시차 1시간인 곳은 짧은 비행이면 조금 이를 수 있음).
    """
    at = lambda day, hhmm: datetime.fromisoformat(f"{day}T{hhmm}")
    arrive = at(out_date, out_arr)
    if at(out_date, out_dep) - arrive > timedelta(hours=2):
        arrive += timedelta(days=1)
    return (at(back_date, back_dep) - arrive).total_seconds() / 3600


def departed(day: str, dep_time: str, now: datetime) -> bool:
    """가는 편이 이미 떠났는지. 출발지가 한국이라 now(한국 시각)와 바로 비교한다."""
    return datetime.fromisoformat(f"{day}T{dep_time}").replace(tzinfo=now.tzinfo) <= now


def best_round_trip(trip: Trip, origin: str, dest: str, options: list, budget: int, max_duration: int,
                    japan: bool, same_airline: bool = False, min_stay: float = 0) -> Deal | None:
    """왕복 조합(RoundTrip) 중 조건에 맞는 가장 싼 것 (없으면 None)."""
    ok = [r for r in options
          if ok_leg(r.out, max_duration, trip.min_depart_hour) and ok_leg(r.back, max_duration)
          and (not same_airline or airline_code(r.out) == airline_code(r.back))
          and stay_hours(r.out.date, r.out.dep_time, r.out.arr_time, r.back.date, r.back.dep_time) >= min_stay]
    # 같은 값이면 일찍 가고 늦게 오는 편
    best = min(ok, key=lambda r: (r.total, r.out.dep_time, -int(r.back.dep_time.replace(":", ""))), default=None)
    if best is None or best.total > budget:
        return None
    return Deal(trip, origin, dest, best.out, best.back, japan, fare=best.total,
                source=best.source, url=best.url, at=best.at)


def sort_deals(deals: list[Deal]) -> list[Deal]:
    """일본 먼저, 그다음 가격순."""
    return sorted(deals, key=lambda d: (not d.japan, d.total, d.trip.depart))
