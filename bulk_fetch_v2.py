#!/usr/bin/env python3
"""Fetch JRA results from a user-provided manifest. No fabricated JRA race IDs."""
import argparse,csv,re,time,urllib.request,urllib.error
from pathlib import Path
from bs4 import BeautifulSoup

def clean(x):return re.sub(r'\s+',' ',x or '').strip()
def parse_page(html, m):
    soup=BeautifulSoup(html,'html.parser')
    title=clean(soup.h1.get_text(' ',strip=True)) if soup.h1 else ''
    page_text=soup.get_text(' ',strip=True)
    distance_match=re.search(r'距離・コース\s*(\d{3,4})\s*m',page_text)
    distance=distance_match.group(1) if distance_match else ''
    surface='障害' if '障害' in title else '' # Do not guess turf/dirt from title or distance
    ground_match=re.search(r'馬場状態\s*(良|稍重|重|不良)',page_text)
    ground=ground_match.group(1) if ground_match else ''
    table=None
    for t in soup.find_all('table'):
        trs=t.find_all('tr')
        if not trs:continue
        heads=[clean(c.get_text(' ',strip=True)) for c in trs[0].find_all(['th','td'])]
        if all(k in heads for k in ('着順','馬番','馬名')):table=t;break
    if table is None:raise ValueError('着順表なし')
    rows=[]; seen=set()
    for tr in table.find_all('tr')[1:]:
        vals=[clean(c.get_text(' ',strip=True)) for c in tr.find_all(['th','td'])]
        if len(vals)<10:continue
        finish,frame,num,horse,jockey,trainer,finish_time,margin,ag,pop=vals[:10]
        if not finish.isdigit():continue
        if not num.isdigit() or int(num)<1 or int(num)>18:raise ValueError('不正な馬番')
        if num in seen:raise ValueError('馬番重複')
        seen.add(num)
        rows.append(dict(race_key=m['race_key'],race_id='',date=m['date'],venue=m['venue'],race_no=m['race_no'],finish=finish,frame=frame,horseNumber=num,horse=horse,jockey=jockey,trainer=trainer,finish_time=finish_time,margin=margin,final_3f=ag,popularity=pop,distance=distance,surface=surface,ground=ground,race_title=title,source_url=m['result_url']))
    if not rows:raise ValueError('数字着順なし')
    return rows

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--manifest',default='manifest_612.csv');ap.add_argument('--delay',type=float,default=1.5);ap.add_argument('--limit',type=int,default=0);args=ap.parse_args()
    with open(args.manifest,encoding='utf-8-sig',newline='') as f:manifest=list(csv.DictReader(f))
    if args.limit:manifest=manifest[:args.limit]
    fields=['race_key','race_id','date','venue','race_no','finish','frame','horseNumber','horse','jockey','trainer','finish_time','margin','final_3f','popularity','distance','surface','ground','race_title','source_url']
    with open('results_staging_v2.csv','w',encoding='utf-8-sig',newline='') as results,open('fetch_log_v2.csv','w',encoding='utf-8-sig',newline='') as log:
        rw=csv.DictWriter(results,fieldnames=fields);rw.writeheader()
        lw=csv.DictWriter(log,fieldnames=['race_key','date','venue','race_no','status','rows','note','url']);lw.writeheader()
        for i,m in enumerate(manifest,1):
            try:
                req=urllib.request.Request(m['result_url'],headers={'User-Agent':'Mozilla/5.0 (compatible; JRADataResearch/1.0)'})
                with urllib.request.urlopen(req,timeout=25) as response:html=response.read()
                rows=parse_page(html,m)
                # Ensure the page is the intended race, not an unexpected redirect or error page
                soup=BeautifulSoup(html,'html.parser')
                heading=clean(soup.get_text(' ',strip=True)[:300])
                if f"第{int(m['race_no'])}R" not in heading:raise ValueError('レース番号がページ冒頭に一致しない')
                rw.writerows(rows);status='ok';note='';n=len(rows)
            except Exception as e:status='error';note=f'{type(e).__name__}: {str(e)[:200]}';n=0
            lw.writerow(dict(race_key=m['race_key'],date=m['date'],venue=m['venue'],race_no=m['race_no'],status=status,rows=n,note=note,url=m['result_url']))
            results.flush();log.flush()
            print(f'{i}/{len(manifest)} {m["race_key"]}: {status} {n}',flush=True)
            if i<len(manifest):time.sleep(args.delay)

if __name__=='__main__':main()
