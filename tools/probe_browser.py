"""진단용: GitHub Actions에서 브라우저로 Google Flights 결과가 나오는지 확인."""
import asyncio, json, sys
from playwright.async_api import async_playwright

URLS = {
    "ui_tfs": "https://www.google.com/travel/flights/search?tfs=CBwQARoeEgoyMDI3LTAxLTA5agcIARIDSUNOcgcIARIDS0lYQAFIAXABggELCP___________wGYAQI&hl=ko&curr=KRW",
    "old_tfs": "https://www.google.com/travel/flights/search?tfs=GhwSCjIwMjctMDEtMDkoAGoFEgNJQ05yBRIDS0lYQgMBAQJIAZgBAg==&hl=ko&curr=KRW",
    "q": "https://www.google.com/travel/flights?q=Flights%20to%20KIX%20from%20ICN%20on%202027-01-09%20oneway&hl=ko&curr=KRW",
}

async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        for name, url in URLS.items():
            ctx = await b.new_context(locale="ko-KR", viewport={"width": 1300, "height": 900})
            p = await ctx.new_page()
            rpcs = []
            async def on_resp(r):
                u = r.url
                if "FlightsFrontendService" in u or "batchexecute" in u:
                    try:
                        body = await r.text()
                    except Exception:
                        body = ""
                    rpcs.append((u.split("?")[0].split("/")[-1], u.split("rpcids=")[1].split("&")[0] if "rpcids=" in u else "", len(body)))
                    if "GetShoppingResults" in u or len(body) > 20000:
                        open(f"probe/{name}_{len(rpcs)}.txt", "w").write(u + "\n" + body)
            p.on("response", on_resp)
            await p.goto(url, wait_until="domcontentloaded", timeout=60000)
            await p.wait_for_timeout(20000)
            t = (await p.inner_text("body")).replace("\n", " | ")
            i = t.find("₩")
            print("=====", name, "final:", p.url)
            print("WON", i, t[max(0, i - 300): i + 600] if i >= 0 else t[:500])
            print("RPCS", rpcs)
            await p.screenshot(path=f"probe/{name}.png")
            open(f"probe/{name}.html", "w").write(await p.content())
            await ctx.close()
        await b.close()

asyncio.run(main())
