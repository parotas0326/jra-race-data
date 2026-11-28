#!/usr/bin/env python3
"""Collect race-result tables into a separate staging CSV; never auto-merge into training data."""
import argparse, csv, re, time, json
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from bs4 import BeautifulSoup

HEADERS=["race_id","date","venue","race_no","finish","frame","horseNumber","horse",
         "jockey","trainer","finish_time","margin","final_3f","popularity",
         "distance","surface","ground","source_url"]
def clean(s):
    return re.sub(r"\s+"," ",s or "").strip()
def parse(html, m):
    soup=BeautifulSoup(html,"html.parser")
    tables=soup.find_all("table")
    table=None
    for t in tables:
        headers=[clean(x.get_text(" ",strip=True)) for x in t.find_all("tr")[0].find_all(["th","td"])] if t.find("tr") else []
        if "着順" in headers and "馬番" in headers and "馬名" in headers:
            table=t;break
    if table is None: raise ValueError("着順表が見つからない")
    rows=[]
    for tr in table.find_all("tr")[1:]:
        vals=[clean(td.get_text(" ",strip=True)) for td in tr.find_all(["th","td"])]
        if len(vals)<10:continue
        finish,frame,num,horse,jockey,trainer,t,margin,ag,pop=vals[:10]
        if not finish.isdigit():continue
        rows.append(dict(race_id=m["race_id"],date=m["date"],venue=m["venue"],
            race_no=m["race_no"],finish=finish,frame=frame,horseNumber=num,
            horse=horse,jockey=jockey,trainer=trainer,finish_time=t,
            margin=margin,final_3f=ag,popularity=pop,
            distance="",surface="",ground="",source_url=m["result_url"]))
    if not rows: raise ValueError("完走馬が0頭")
    if len({r["horseNumber"] for r in rows})!=len(rows):raise ValueError("馬番重複")
    if len(rows)>int(m["field_size"]):raise ValueError("出走頭数超過")
    return rows
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--manifest",default="manifest_948.csv")
    ap.add_argument("--out",default="results_staging.csv")
    ap.add_argument("--log",default="fetch_log.csv")
    ap.add_argument("--delay",type=float,default=1.5)
    ap.add_argument("--limit",type=int,default=0,help="0 means all")
    a=ap.parse_args()
    with open(a.manifest,encoding="utf-8-sig",newline="") as f: manifest=list(csv.DictReader(f))
    if a.limit:manifest=manifest[:a.limit]
    out=Path(a.out);log=Path(a.log)
    done=set()
    if log.exists():
        with log.open(encoding="utf-8-sig",newline="") as f:
            done={r["race_id"] for r in csv.DictReader(f) if r["status"]=="ok"}
    with out.open("a",encoding="utf-8-sig",newline="") as f_out,log.open("a",encoding="utf-8-sig",newline="") as f_log:
        writer=csv.DictWriter(f_out,fieldnames=HEADERS)
        logger=csv.DictWriter(f_log,fieldnames=["race_id","status","rows","note"])
        if out.stat().st_size==0:writer.writeheader()
        if log.stat().st_size==0:logger.writeheader()
        for i,m in enumerate(manifest,1):
            if m["race_id"] in done:continue
            status="error";count=0;note=""
            try:
                req=Request(m["result_url"],headers={"User-Agent":"ResearchDataCollector/1.0 (personal research)"})
                with urlopen(req,timeout=20) as resp: html=resp.read().decode("utf-8",errors="replace")
                rows=parse(html,m)
                writer.writerows(rows);f_out.flush()
                status="ok";count=len(rows)
                if count<int(m["field_size"]):note="頭数差あり（取消・除外・中止等を要照合）"
            except Exception as e:note=str(e)[:250]
            logger.writerow(dict(race_id=m["race_id"],status=status,rows=count,note=note));f_log.flush()
            print(f"{i}/{len(manifest)} {m['race_id']} {status} {count} {note}",flush=True)
            time.sleep(max(a.delay,0))
if __name__=="__main__":main()
