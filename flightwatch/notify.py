"""텔레그램 알림."""

import html
import time
from datetime import date

import requests

from .match import Deal

SOURCES = {"kiwi": ("Kiwi 가격", "Kiwi.com"), "google": ("구글 가격", "구글 항공권"),
           "aviaseek": ("AviaSeek 가격", "AviaSeek")}  # 가격을 가져온 곳: (표시, 링크 이름)
WEEKDAY_KO = "월화수목금토일"
MAX_LEN = 3800  # 텔레그램 한도 4096자
SITE_URL = "https://itemize.github.io/flight-watch/"
SITE_LINK = f'🌐 <a href="{SITE_URL}">웹페이지에서 전체 보기</a>'


def _d(day) -> str:
    return f"{day.month}/{day.day}({WEEKDAY_KO[day.weekday()]})"


def format_deal(d: Deal, city: str, origin_name: str, url: str, prev_total: int | None) -> str:
    flag = "🇯🇵 " if d.japan else ""
    drop = f" (⬇ {prev_total:,}원에서)" if prev_total else ""
    price = lambda l: f" · {l.price:,}원" if l.price else ""
    return (
        f"{flag}<b>{html.escape(origin_name)} → {html.escape(city)}</b> · {d.trip.name}\n"
        f"💰 <b>{d.total:,}원</b> (3인 왕복{' · ' + SOURCES[d.source][0] if d.source in SOURCES else ''}){drop}\n"
        f"🛫 {_d(d.trip.depart)} {d.out.dep_time}→{d.out.arr_time} {html.escape(d.out.airline)} {d.out.flight_no}"
        f"{price(d.out)}\n"
        f"🛬 {_d(d.trip.ret)} {d.back.dep_time}→{d.back.arr_time} {html.escape(d.back.airline)} {d.back.flight_no}"
        f"{price(d.back)}\n"
        f'<a href="{html.escape(url)}">{SOURCES[d.source][1] if d.source in SOURCES else "예약 사이트"}에서 보기</a>'
    )


def format_listed(d: dict, old: bool = False) -> str:
    """웹페이지 데이터(docs/data/deals.json)의 항공권 하나를 목록용으로 짧게. old: 확인한 지 오래된 가격."""
    day = lambda s: _d(date.fromisoformat(s))
    flag = "🇯🇵 " if d["japan"] else ""
    o, b = d["out"], d["back"]
    return (
        f"{flag}<b>{html.escape(d['origin_name'])} → {html.escape(d['city'])}</b> · {html.escape(d['trip'])}\n"
        f"{day(d['depart'])}~{day(d['ret'])} · <b>{d['total']:,}원</b>{' (' + SOURCES[d['source']][0] + ')' if d.get('source') in SOURCES else ''}{' · ⏳ 오래된 가격' if old else ''}\n"
        f"{html.escape(o['airline'])} {o['flight_no']} {o['dep']} / {b['flight_no']} {b['dep']} · "
        f'<a href="{html.escape(d["url"])}">보기</a>'
    )


def chunk(blocks: list[str], header: str) -> list[str]:
    """여러 메시지로 나누고, 마지막 메시지 끝에 웹페이지 링크를 붙인다."""
    msgs, cur = [], header
    for b in [*blocks, SITE_LINK]:
        if len(cur) + len(b) + 2 > MAX_LEN:
            msgs.append(cur)
            cur = ""
        cur = (cur + "\n\n" + b) if cur else b
    if cur:
        msgs.append(cur)
    return msgs


def send(token: str, chat_id: str, text: str, tries: int = 3, wait: float = 5) -> None:
    """텔레그램 발송. 응답이 없거나 서버 오류·요청 제한이면 잠시 뒤 다시 시도한다.

    응답만 늦은 경우엔 같은 메시지가 두 번 갈 수 있지만, 알림을 놓치는 것보다 낫다.
    """
    for i in range(tries):
        last = i == tries - 1
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
                timeout=30,
            )
        except (requests.Timeout, requests.ConnectionError):
            if last:
                raise
        else:
            if last or not (r.status_code == 429 or r.status_code >= 500):
                r.raise_for_status()
                return
        time.sleep(wait * (i + 1))
