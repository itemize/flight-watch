"""Google Flights 직항 검색 (편도, 왕복).

검색 주소는 fast-flights 로 만들고, 결과는 세 가지 방법으로 읽는다 (config.yaml 의 google.method).

- fast-flights: fast-flights 와 같은 요청(primp)으로 검색 페이지를 내려받아 페이지 안에 든 결과를 읽는다.
  조회 하나에 1~2초. 다만 페이지에는 첫 화면용 일부만 들어 있다. 항공사가 몇 곳 빠지거나,
  항공편이 있는데도 목록이 비어 오거나, 브라우저의 최종 가격보다 높게 나올 때가 있다.
  그래서 "찾은 것은 진짜지만, 못 찾았다고 없는 것은 아니다".
- browser: 실제 Chrome(Playwright)으로 페이지를 열어 페이지가 받아 오는 결과(GetShoppingResults)를 읽는다.
  전체 항공편과 최종 가격이 나오지만 조회 하나에 5~20초가 걸리고 절반쯤은 거절되어 다시 물어야 한다.
- auto (기본): fast-flights 로 먼저 묻고, 예산(cap) 안 조합을 못 찾았을 때만 browser 로 다시 묻는다.
  Playwright 가 없으면 fast-flights 만 쓴다.

2026년 12월부터 Google 은 접속한 곳에 따라 결과를 페이지에 넣지 않고(결과 없는 껍데기 페이지),
가끔은 "Verifying your request..." 확인 페이지를 준다. 집 인터넷 회선에서는 대부분 결과가 들어 있지만
GitHub Actions 같은 서버에서는 거의 항상 껍데기 페이지이고 browser 도 거절되어, 집 PC 에서만 쓸 수 있다.
"""

import atexit
import json
import random
import time
from dataclasses import dataclass

from fast_flights import FlightQuery, Passengers, create_query
from primp import Client
from selectolax.lexbor import LexborHTMLParser

URL = "https://www.google.com/travel/flights"
# 페이지에 어떤 순서·기준으로 담아 달라고 할지 (tfu). 아래 값은 "가격순 정렬 + 최저가 기준"으로,
# jamexhuang/flights 포크(ShoppingOptions.tfu)가 쓰는 것과 같다: 12 0A {08 정렬(2=가격) 10 00 18 00 20 기준(2=최저가) 28 0F}
# 최저가 기준이면 노선에 따라 더 많은 항공편과 더 싼 요금이 들어온다 (인천-오사카: 19편 946,200원 → 41편 909,369원).
# fast-flights 원본의 "EgQIABABIgA" 는 값을 안 넣은 것과 결과가 같았다.
TFU = "EgoIAhAAGAAgAigP"
RPC = "FlightsFrontendService/GetShoppingResults"  # 페이지가 결과를 받아 오는 요청
TIMEOUT_SEC = 30
METHODS = ("auto", "fast-flights", "browser")
method = "auto"


@dataclass(frozen=True)
class Leg:
    origin: str
    dest: str
    date: str          # YYYY-MM-DD
    dep_time: str      # HH:MM
    arr_time: str      # HH:MM
    duration: int      # 분
    airline: str
    flight_no: str     # 예: 7C1305
    price: int         # 전체 인원 합산, KRW

    @property
    def dep_hour(self) -> int:
        return int(self.dep_time[:2])


class FetchError(Exception):
    pass


class Blocked(FetchError):
    """Google 의 브라우저 확인(Verifying your request / 비정상 트래픽)을 통과하지 못함.

    접속한 곳(IP)을 보고 막는 것이라 다시 물어도 같다. GitHub Actions 같은 서버에서는 늘 이렇게 된다.
    """


class EmptyResult(Exception):
    """조회는 됐는데 항공편 0건 (노선이 없거나, 그날 인원수만큼 좌석이 없음)."""


def _hhmm(value) -> str:
    padded = [*(value or []), None, None]
    return f"{padded[0] or 0:02d}:{padded[1] or 0:02d}"


def build_query(legs: list[tuple[str, str, str]], passengers: dict, trip: str = "one-way",
                min_depart_hour: int | None = None):
    flights = [
        FlightQuery(date=d, from_airport=o, to_airport=t, max_stops=0,
                    earliest_departure_hour=(min_depart_hour if i == 0 else None))
        for i, (o, t, d) in enumerate(legs)
    ]
    return create_query(
        flights=flights,
        trip=trip,
        passengers=Passengers(adults=passengers.get("adults", 1), children=passengers.get("children", 0)),
        currency="KRW",
        language="ko",
    )


class NotEmbedded(FetchError):
    """페이지는 받았는데 결과가 들어 있지 않음 (브라우저에서 따로 받아 오게 만든 껍데기 페이지, 또는 확인 페이지)."""


def parse_html(html: str) -> list[Leg]:
    if "Verifying" in html[:400]:
        raise NotEmbedded("확인 페이지(Verifying your request)를 받음")
    script = LexborHTMLParser(html).css_first(r"script.ds\:1")
    if script is None:
        raise NotEmbedded("결과 데이터가 없음 (차단 또는 페이지 구조 변경)")
    js = script.text()
    data = js.split("data:", 1)[1].rsplit(",", 1)[0]
    if data.endswith("errorHasStatus: true"):
        return []
    payload = json.loads(data)
    if len(payload) < 4:  # 항공편이 없는 날도 목록 자리(2, 3번)는 있다. 자리 자체가 없으면 껍데기 페이지
        raise NotEmbedded("페이지에 결과가 들어 있지 않음 (서버 접속이면 늘 이렇게 됨)")
    return parse_payload(payload)


def fetch_html(q) -> str:
    """fast_flights.fetch_flights_html 과 같은 요청에 시간 제한과 tfu(최저가 기준) 만 더함."""
    client = Client(impersonate="chrome_145", impersonate_os="macos", referer=True,
                    cookie_store=True, timeout=TIMEOUT_SEC)
    return client.get(URL, params={**q.params(), "tfu": TFU}).text


def parse_rpc(text: str) -> list[Leg]:
    """GetShoppingResults 응답 → 항공편. 결과가 여러 조각으로 나뉘어 오고, 뒤 조각일수록 완성된 목록이다."""
    legs: list[Leg] = []
    for line in text.split("\n"):
        if not line.startswith('[["wrb.fr"'):
            continue
        try:
            rows = json.loads(line)
        except ValueError:
            continue
        for row in rows:
            if len(row) > 2 and isinstance(row[2], str):
                try:
                    found = parse_payload(json.loads(row[2]))
                except ValueError:
                    continue
                legs = found or legs
    if not legs and "ErrorResponse" in text:
        raise FetchError("Google 이 조회를 거절함 (브라우저 확인 실패)")
    return legs


def parse_payload(payload: list) -> list[Leg]:
    legs = []
    for section in (2, 3):  # 2: 최적 항공편, 3: 기타 항공편
        block = payload[section] if len(payload) > section else None
        if not block or not block[0]:
            continue
        for item in block[0]:
            try:
                flight, price_info = item[0], item[1]
                segments = flight[2]
                if len(segments) != 1:
                    continue  # 직항만
                price = price_info[0][1] if price_info and price_info[0] else None
                if not price:
                    continue
                s = segments[0]
                fno = s[22] if len(s) > 22 and s[22] else None
                legs.append(Leg(
                    origin=s[3],
                    dest=s[6],
                    date="%04d-%02d-%02d" % tuple(s[20]),
                    dep_time=_hhmm(s[8]),
                    arr_time=_hhmm(s[10]),
                    duration=int(s[11]),
                    airline=(fno[3] if fno and len(fno) > 3 and fno[3] else ", ".join(flight[1])),
                    flight_no=(f"{fno[0]}{fno[1]}" if fno else ""),
                    price=int(price),
                ))
            except (IndexError, TypeError, ValueError):
                continue

    # 같은 편이 두 섹션에 겹치면 싼 것 하나만
    best: dict[tuple, Leg] = {}
    for leg in legs:
        key = (leg.flight_no or leg.airline, leg.date, leg.dep_time)
        if key not in best or leg.price < best[key].price:
            best[key] = leg
    return sorted(best.values(), key=lambda l: l.price)


class Browser:
    """Chrome 창 하나를 띄워 두고 검색 페이지를 차례로 연다. 만든 스레드에서만 써야 한다."""

    def __init__(self):
        self._pw = self._browser = self._page = None

    def _open(self):
        from playwright.sync_api import sync_playwright  # 구글을 쓸 때만 필요
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(channel="chrome", headless=False)
        except Exception as e:
            self.close()
            raise FetchError(f"Chrome 을 띄우지 못함 (Chrome 설치, 서버에서는 xvfb-run 필요): {str(e)[:200]}")
        self._page = self._browser.new_context(locale="ko-KR", timezone_id="Asia/Seoul").new_page()
        atexit.register(self.close)

    def fetch_legs(self, url: str) -> list[Leg]:
        if self._page is None:
            self._open()
        page = self._page
        try:
            with page.expect_response(lambda r: RPC in r.url, timeout=TIMEOUT_SEC * 1000) as info:
                page.goto(url, wait_until="commit", timeout=TIMEOUT_SEC * 1000)
            return parse_rpc(info.value.text())  # text() 는 조각이 다 올 때까지 기다림
        except FetchError:
            raise
        except Exception as e:
            # 결과 요청이 없었으면 예전처럼 페이지 안에 결과가 들어 있는지 본다
            try:
                legs = parse_html(page.content())
            except Exception:
                legs = []
            if legs:
                return legs
            if "/sgsync" in page.url or "/sorry" in page.url or page.title().startswith("Verifying"):
                raise Blocked("Google 브라우저 확인을 통과하지 못함 (이 컴퓨터의 접속 위치에서는 조회 불가)")
            raise FetchError(f"결과를 받지 못함: {type(e).__name__} (페이지 제목: {page.title()[:40]})")

    def close(self):
        for obj, method in ((self._browser, "close"), (self._pw, "stop")):
            try:
                obj and getattr(obj, method)()
            except Exception:
                pass
        self._pw = self._browser = self._page = None


_browser = Browser()


def configure(name: str) -> None:
    global method
    if name not in METHODS:
        raise ValueError(f"google.method 는 {METHODS} 중 하나여야 함: {name!r}")
    method = name


def _has_playwright() -> bool:
    import importlib.util
    return importlib.util.find_spec("playwright") is not None


def fetch_legs(q, how: str = "fast-flights") -> list[Leg]:
    if how == "browser":
        return _browser.fetch_legs(q.url())
    return parse_html(fetch_html(q))


def close() -> None:
    _browser.close()


def search_one_way(origin: str, dest: str, date: str, passengers: dict,
                   min_depart_hour: int | None = None, retries: int = 4,
                   delay: float = 1.0) -> list[Leg]:
    """편도 직항 목록. 항공편(또는 인원수만큼의 좌석)이 없으면 EmptyResult.

    auto 에서는 fast-flights 로 항공편을 못 받았을 때 browser 로 다시 묻는다.
    """
    q = build_query([(origin, dest, date)], passengers, min_depart_hour=min_depart_hour or None)
    legs, last = [], None
    for how in _ways():
        try:
            legs = _ask(q, retries, delay, how)
        except Blocked:
            raise
        except FetchError as e:
            last = e
            continue
        last = None
        if legs:
            return legs
    if last:
        raise FetchError(f"{origin}->{dest} {date}: {last}")
    raise EmptyResult(f"{origin}->{dest} {date}: 항공편 0건")


def _ways() -> list[str]:
    """이번 설정에서 차례로 써 볼 방법."""
    if method != "auto":
        return [method]
    return ["fast-flights", "browser"] if _has_playwright() else ["fast-flights"]


def _pb_str(field: int, value: str) -> bytes:
    data = value.encode()
    return bytes([field << 3 | 2, len(data)]) + data


def with_outbound(q, leg: Leg):
    """왕복 검색에서 가는 편을 고른 상태로 만든다 (페이지에서 가는 편을 눌렀을 때 주소에 붙는 것과 같은 정보)."""
    picked = (_pb_str(1, leg.origin) + _pb_str(2, leg.date) + _pb_str(3, leg.dest)
              + _pb_str(5, leg.flight_no[:2]) + _pb_str(6, leg.flight_no[2:]))
    q.flight_data[0].MergeFromString(bytes([4 << 3 | 2, len(picked)]) + picked)
    return q


def _ask(q, retries: int, delay: float, how: str = "fast-flights") -> list[Leg]:
    """거절되면 다시 묻는다. Google 은 같은 조회도 가끔 거절(확인 페이지 등)했다가 다시 물으면 답한다."""
    last: Exception | None = None
    for attempt in range(retries):
        try:
            time.sleep(delay * random.uniform(0.5, 1.5))
            return fetch_legs(q, how)
        except Blocked:
            raise
        except Exception as e:  # 거절, 네트워크 오류, 파싱 오류
            last = e
            if attempt < retries - 1:
                time.sleep(2 + attempt * 2)
    raise FetchError(str(last))


def search_round_trip(origin: str, dest: str, depart: str, ret: str, passengers: dict,
                      cap: int | None = None, expand: int = 2, ok_out=None,
                      retries: int = 4, delay: float = 1.0, how: str | None = None) -> list[tuple[Leg, Leg, int]]:
    """왕복 직항 검색 → (가는 편, 오는 편, 전체 인원 왕복 총액) 목록. how 를 주면 그 방법 하나만 쓴다.

    Google 왕복 검색은 두 단계다. 먼저 가는 편 목록이 '그 편으로 갈 때의 왕복 최저가'와 함께 나오고,
    가는 편을 하나 골라야 오는 편과 왕복 총액이 나온다. 그래서 왕복 최저가가 cap 이하이고
    ok_out(가는 편) 조건에 맞는 가는 편을 싼 순서로 expand 개만 골라 오는 편을 받아 온다.
    가는 편이 하나도 없으면 EmptyResult, 있는데 cap 을 넘으면 빈 목록.

    auto 에서는 fast-flights 로 조합을 하나도 못 찾았을 때(0건·예산 초과·조회 실패) browser 로 다시 묻는다.
    fast-flights 가 보는 페이지에는 일부 항공편만 들어 있어서, 못 찾았다고 없는 것이 아니기 때문이다.
    """
    result: list | Exception = []
    for way in ([how] if how else _ways()):
        try:
            result = _round_trip(way, origin, dest, depart, ret, passengers, cap, expand, ok_out, retries, delay)
        except Blocked:
            raise
        except (FetchError, EmptyResult) as e:
            result = e
            continue
        if result:
            return result
    if isinstance(result, Exception):
        raise result
    return result


def _round_trip(how: str, origin: str, dest: str, depart: str, ret: str, passengers: dict,
                cap: int | None, expand: int, ok_out, retries: int, delay: float) -> list[tuple[Leg, Leg, int]]:
    legs = [(origin, dest, depart), (dest, origin, ret)]
    where = f"{origin}->{dest} {depart}~{ret}"
    try:
        outs = _ask(build_query(legs, passengers, trip="round-trip"), retries, delay, how)
    except Blocked:
        raise
    except FetchError as e:
        raise FetchError(f"{where}: {e}")
    if not outs:
        raise EmptyResult(f"{where}: 항공편 0건")
    picked = [o for o in outs if o.flight_no and (cap is None or o.price <= cap) and (ok_out is None or ok_out(o))][:expand]
    combos, last = [], None
    for out in picked:
        try:
            backs = _ask(with_outbound(build_query(legs, passengers, trip="round-trip"), out), retries, delay, how)
        except Blocked:
            raise
        except FetchError as e:
            last = e
            continue
        combos += [(out, back, back.price) for back in backs if (back.origin, back.dest, back.date) == (dest, origin, ret)]
    if picked and not combos and last:
        raise FetchError(f"{where}: {last}")
    return combos


def round_trip_url(origin: str, dest: str, depart: str, ret: str, passengers: dict) -> str:
    q = build_query([(origin, dest, depart), (dest, origin, ret)], passengers, trip="round-trip")
    return q.url()
