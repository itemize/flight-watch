"""진단용: 호출 간격별 Kiwi.com MCP 성공률 (동시 1개, 재시도 없음)."""
import json, time, requests
URL="https://mcp.kiwi.com"; H={"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
D=["KIX","TAO","PEK","TPE","HKG","DLC","PVG","FUK","NRT","OKA"]
def one(d, s):
    a={"flyFrom":"ICN","flyTo":d,"departureDate":"02/01/2027","departureDateTo":"27/02/2027","nights_in_dst_from":1,
       "nights_in_dst_to":1,"fly_days":"6","ret_fly_days":"0","adults":2,"children":1,"currency":"KRW","max_sector_stopovers":0}
    r=s.post(URL,json={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search-flight","arguments":a}},headers=H,timeout=90)
    t=r.text
    if "event-stream" in r.headers.get("content-type",""): t=[l[5:].strip() for l in t.splitlines() if l.startswith("data:")][-1]
    j=json.loads(json.loads(t)["result"]["content"][0]["text"])
    return j.get("error"), j["resultsCount"], {k:v for k,v in r.headers.items() if any(x in k.lower() for x in("limit","retry","server","via","ray","cache"))}
for label,gap,n,keep in [("gap1",1,20,True),("gap5",5,20,True),("gap10",10,15,True),("gap5-newconn",5,15,False)]:
    s=requests.Session(); out=""; hd=None
    for i in range(n):
        try:
            e,c,hd=one(D[i%10], s if keep else requests.Session()); out+="X" if e else "."
        except Exception as ex: out+="E"
        time.sleep(gap)
    print("PACE",label,out,hd,flush=True)
