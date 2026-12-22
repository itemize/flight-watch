"""진단용: Kiwi.com MCP 검색 (성인2+어린이1, KRW, 직항, 토→일)."""
import json
import requests

URL = "https://mcp.kiwi.com"
H = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def parse(r):
    if "event-stream" in r.headers.get("content-type", ""):
        d = [l[5:].strip() for l in r.text.splitlines() if l.startswith("data:")]
        return json.loads(d[-1])
    return r.json()


s = requests.Session()
r = s.post(URL, json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                      "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                 "clientInfo": {"name": "flight-watch", "version": "0.1"}}}, headers=H, timeout=30)
print("INIT", r.status_code)
if r.headers.get("mcp-session-id"):
    H["mcp-session-id"] = r.headers["mcp-session-id"]
s.post(URL, json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=H, timeout=30)
for i, dest in enumerate(["KIX", "FUK", "TAO"]):
    args = {"flyFrom": "ICN", "flyTo": dest, "departureDate": "01/01/2027", "departureDateTo": "28/02/2027",
            "nights_in_dst_from": 1, "nights_in_dst_to": 1, "fly_days": "6", "ret_fly_days": "0",
            "adults": 2, "children": 1, "currency": "KRW", "locale": "ko", "max_sector_stopovers": 0}
    res = parse(s.post(URL, json={"jsonrpc": "2.0", "id": 10 + i, "method": "tools/call",
                                  "params": {"name": "search-flight", "arguments": args}}, headers=H, timeout=120))
    d = json.loads(res["result"]["content"][0]["text"])
    best = min(d["itineraries"], key=lambda x: x["price"]) if d["itineraries"] else None
    print("KIWI", dest, d["resultsCount"], best and (round(best["price"]), best["outbound"]["departureTime"],
                                                     best["outbound"]["segments"][0]["flightNumber"]))
