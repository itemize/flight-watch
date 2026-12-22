"""진단용: Actions에서 네이버 조회 속도별 성공률."""
import sys, time
from concurrent.futures import ThreadPoolExecutor
from flightwatch import naver

PAX = {"adults": 2, "children": 1}
DESTS = ["KIX", "FUK", "NRT", "OKA", "TAO", "CTS", "NGO", "TPE", "HKG", "KOJ"]
DATES = [("2027-01-09", "2027-01-10"), ("2027-01-16", "2027-01-17"), ("2027-01-23", "2027-01-24"),
         ("2027-01-30", "2027-01-31"), ("2027-02-06", "2027-02-07"), ("2027-02-13", "2027-02-14"),
         ("2027-02-20", "2027-02-21"), ("2027-02-27", "2027-02-28"), ("2027-01-08", "2027-01-10"),
         ("2027-01-15", "2027-01-17"), ("2027-01-22", "2027-01-24"), ("2027-01-29", "2027-01-31")]


def one(a):
    d, dep, ret = a
    t = time.time()
    try:
        r = naver._session().post(naver.SEARCH_URL, json=naver.build_body("ICN", d, dep, ret, PAX),
                                  headers=naver.HEADERS, timeout=60)
        return f"{time.strftime('%H:%M:%S')} {d} {dep} {r.status_code} {time.time() - t:.1f}s {len(r.content)}"
    except Exception as e:
        return f"{time.strftime('%H:%M:%S')} {d} {dep} ERR {str(e)[:80]}"


mode = sys.argv[1]
if mode == "long":
    jobs = [(d, dep, ret) for dep, ret in DATES for d in DESTS]
    with ThreadPoolExecutor(3) as p:
        for i, line in enumerate(p.map(one, jobs)):
            print("LONG", i, line, flush=True)
    sys.exit()
jobs = [(d, dep, ret) for dep, ret in DATES for d in DESTS]
if mode == "seq":
    for j in jobs[:15]:
        print("SEQ", one(j), flush=True)
        time.sleep(2)
else:
    with ThreadPoolExecutor(3) as p:
        for line in p.map(one, jobs[15:]):
            print("PAR", line, flush=True)
