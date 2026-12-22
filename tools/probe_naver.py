"""네이버 항공권 비공식 API 시험: 왕복 직항, 성인2+어린이1."""
import json
import sys
import time

import requests

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36")
H = {"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
     "Referer": "https://flight.naver.com/", "Origin": "https://flight.naver.com"}

o, d, dep, ret = (sys.argv[1:5] + ["ICN", "KIX", "20270109", "20270110"][len(sys.argv) - 1:])[:4]

s = requests.Session()
r = s.get("https://flight.naver.com/", headers=H, timeout=30)
print("HOME", r.status_code, "cookies", list(s.cookies.keys()))

body = {
    "adultCount": 2, "childCount": 1, "infantCount": 0, "device": "pc", "isNonstop": True,
    "seatClass": "Y", "tripType": "RT", "openReturnDays": 0, "initialRequest": True,
    "itineraries": [
        {"departureLocationCode": o, "departureLocationType": "airport",
         "arrivalLocationCode": d, "arrivalLocationType": "airport", "departureDate": dep},
        {"departureLocationCode": d, "departureLocationType": "airport",
         "arrivalLocationCode": o, "arrivalLocationType": "airport", "departureDate": ret},
    ],
    "flightFilter": {"filter": {"isSameDepArrAirport": True}, "limit": 50, "skip": 0,
                     "sort": {"adultMinFare": 1}},
}
t = time.time()
r = s.post("https://flight-api.naver.com/flight/international/searchFlights",
           json=body, headers={**H, "Accept": "text/event-stream", "Content-Type": "application/json"},
           timeout=120, stream=True)
print("SEARCH", r.status_code, r.headers.get("content-type"))
raw = r.content.decode("utf-8")
pass
events = [e for e in raw.replace("\r\n", "\n").split("\n\n") if e.strip()]
n, size = len(events), len(raw)
datas = []
for e in events:
    lines = [l[5:].lstrip() if l.startswith("data:") else l for l in e.split("\n") if not l.startswith(("event:", "id:", "retry:"))]
    datas.append("".join(lines))
last = datas[-1] if datas else None
print("EVENTS", n, "bytes", size, "sec", round(time.time() - t, 1))
if not last:
    print("NO DATA", r.text[:500] if not n else "")
    sys.exit()
data = json.loads(last)
st = data.get("status", {})
print("COMPLETED", st.get("isCompleted"), "partners", st.get("completedPartnerCount"), "/", st.get("requestedPartnerCount"))
its = {i["itineraryId"]: i for i in data.get("itineraries", [])}
airlines = st.get("airlinesCodeMap", {})
rows = []
for fm in data.get("fareMappings", []):
    ids = fm["itineraryIds"].split("-")
    best = None
    for f in fm.get("fares", []):
        if not f.get("fareType", "").startswith("A01") or "/" in f.get("fareType", ""):
            continue
        a, c = f.get("adult", {}), f.get("child") or {}
        tot = (a.get("totalFare") or 0) * 2 + (c.get("totalFare") or 0)
        if tot and (best is None or tot < best[0]):
            best = (tot, a.get("totalFare"), c.get("totalFare"), f.get("partnerCode"))
    if best:
        segs = [its[i]["segments"][0] for i in ids if i in its]
        rows.append((best, segs))
rows.sort(key=lambda x: x[0][0])
print("ROWS", len(rows))
for (tot, a, c, p), segs in rows[:10]:
    desc = " / ".join(f"{s['marketingCarrier']['airlineCode']}{s['marketingCarrier']['flightNumber']} "
                      f"{s['departure'].get('date', '')} {s['departure'].get('time', '')}" for s in segs)
    print(f"{tot:>10,}원 (성인 {a:,} 어린이 {c:,}) {p} | {desc}")
