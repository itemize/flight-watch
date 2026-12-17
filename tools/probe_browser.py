"""진단용: GitHub Actions에서 브라우저로 Google Flights 결과가 나오는지 확인."""
import asyncio, json
from urllib.parse import quote
from playwright.async_api import async_playwright

Q = {
    "plain": "Flights to KIX from ICN on 2027-01-09 oneway",
    "pax": "Flights to KIX from ICN on 2027-01-09 oneway nonstop for 2 adults and 1 child",
}


def url(q):
    return f"https://www.google.com/travel/flights?q={quote(q)}&hl=ko&curr=KRW"


def show_body(body: str):
    print("BODY_HEAD", body[:300].replace("\n", "\\n"))
    try:
        txt = body.split("\n", 1)[1] if body.startswith(")]}'") else body
        # 길이 프리픽스 줄 제거 시도
        lines = [l for l in txt.split("\n") if l.startswith("[")]
        outer = json.loads(lines[0])
        inner = json.loads(outer[0][2])
        print("INNER_LEN", len(inner), [type(x).__name__ for x in inner])
        for i in (2, 3):
            blk = inner[i] if len(inner) > i else None
            if blk and blk[0]:
                print(f"SECTION{i}", len(blk[0]))
                item = blk[0][0]
                print(" ITEM0", json.dumps(item, ensure_ascii=False)[:1500])
    except Exception as e:
        print("PARSE_ERR", repr(e))


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        for name, q in Q.items():
            ctx = await b.new_context(locale="ko-KR", viewport={"width": 1300, "height": 900})
            p = await ctx.new_page()
            bodies = []

            async def on_resp(r):
                if "GetShoppingResults" in r.url:
                    try:
                        bodies.append(await r.text())
                    except Exception:
                        pass
            p.on("response", on_resp)
            await p.goto(url(q), wait_until="domcontentloaded", timeout=60000)
            await p.wait_for_timeout(15000)
            t = (await p.inner_text("body")).replace("\n", " | ")
            i = t.find("결과 로드 중")
            print("=====", name, "final:", p.url)
            print("TEXT", t[i: i + 700] if i >= 0 else t[:400])
            print("BODIES", [len(x) for x in bodies])
            if bodies:
                show_body(bodies[-1])
            await ctx.close()
        await b.close()

asyncio.run(main())
