import json, sys, time, collections, datetime as dt
sys.path.insert(0, ".")
import requests, yaml
from concurrent.futures import ThreadPoolExecutor
from flightwatch.dates import weekend_trips
URL="https://mcp.kiwi.com"; H={"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
CAP=int(sys.argv[1]) if len(sys.argv)>1 else 1300000
def parse(r):
    if "event-stream" in r.headers.get("content-type",""):
        return json.loads([l[5:].strip() for l in r.text.splitlines() if l.startswith("data:")][-1])
    return r.json()
cfg=yaml.safe_load(open("config.yaml"))
end=cfg["end_date"]; trips=weekend_trips(dt.date.today(), end, cfg["trips"])
kinds=collections.defaultdict(list)
for t in trips: kinds[((t.depart.weekday()+1)%7,(t.ret-t.depart).days)].append(t.depart)
stats=collections.Counter(); raws=[]
def call(o,d,dow,n,days):
    a={"flyFrom":o,"flyTo":d,"departureDate":days[0].strftime("%d/%m/%Y"),"departureDateTo":days[-1].strftime("%d/%m/%Y"),
       "nights_in_dst_from":n,"nights_in_dst_to":n,"fly_days":str(dow),"ret_fly_days":str((dow+n)%7),
       "adults":2,"children":1,"currency":"KRW","max_sector_stopovers":0,"price_to":CAP}
    j=None
    for att in range(3):
        try:
            r=requests.post(URL,json={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search-flight","arguments":a}},headers=H,timeout=90)
            stats["calls"]+=1; stats["http%d"%r.status_code]+=1
            res=parse(r); j=json.loads(res["result"]["content"][0]["text"])
        except Exception as e:
            stats["err_"+type(e).__name__]+=1; j=None
            if len(raws)<4: raws.append((o,d,str(e)[:200]))
            time.sleep(2*(att+1)); continue
        ms=j.get("searchTimeMs") or 0
        if j.get("resultsCount",0)==0 and ms<50:   # 검색을 안 한 듯한 즉시 빈 응답
            stats["fast_empty"]+=1
            if stats["fast_empty"]<=2: raws.append((o,d,ms,json.dumps(j,ensure_ascii=False)[:700]))
            time.sleep(2*(att+1)); continue
        break
    if j is None: stats["gave_up"]+=1; return []
    if j.get("resultsCount",0)==0:
        stats["empty"]+=1
        if len(raws)<4: raws.append((o,d,j.get("searchTimeMs"),txt[:300]))
    its=j.get("itineraries",[])
    if len(its)>=15 and len(days)>1:   # 15건 상한에 걸리면 기간을 반으로
        stats["split"]+=1; m=len(days)//2
        return call(o,d,dow,n,days[:m])+call(o,d,dow,n,days[m:])
    return its
jobs=[(o,d,dow,n,sorted(v)) for o,oc in cfg["origins"].items() for d in oc["destinations"] for (dow,n),v in kinds.items()]
t0=time.time()
with ThreadPoolExecutor(3) as p: res=list(p.map(lambda j: call(*j), jobs))
found={}
for (o,d,dow,n,days),its in zip(jobs,res):
    for it in its:
        ob,ib=it["outbound"],it["inbound"]
        k=f"{ob['segments'][0]['from']}-{ob['segments'][0]['to']}-{ob['departureTime'][:10]}-{ib['departureTime'][:10]}"
        same=ob["segments"][0]["carrier"]==ib["segments"][0]["carrier"]
        e=found.setdefault(k,{"any":10**9,"same":10**9}); e["any"]=min(e["any"],it["price"])
        if same: e["same"]=min(e["same"],it["price"])
print("jobs",len(jobs),dict(stats),"sec",round(time.time()-t0))
print("candidates",len(found),"<=1.0M any",sum(v["any"]<=1e6 for v in found.values()),"same",sum(v["same"]<=1e6 for v in found.values()))
for k,v in sorted(found.items(),key=lambda x:x[1]["any"])[:15]: print(k,round(v["any"]),round(v["same"]) if v["same"]<10**9 else None)
for x in raws[:4]: print("RAW",x)
json.dump(found,open("/tmp/kiwi_found.json","w"))
