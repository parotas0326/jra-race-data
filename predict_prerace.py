#!/usr/bin/env python3
"""STEP65: historical-as-of pre-race predictions; no result data in entries."""
import argparse, hashlib, json
from datetime import datetime, timezone
from pathlib import Path
import joblib, numpy as np, pandas as pd

REQUIRED=['date','course','race','surface','distance','horseNumber','horse','jockey','trainer','scheduled_start_at']

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--entries',required=True);ap.add_argument('--model',required=True);ap.add_argument('--history',required=True);ap.add_argument('--out',required=True);ap.add_argument('--as-of',default=None,help='YYYY-MM-DD: only historical dates before this date; must equal race date for single-day entries');ap.add_argument('--allow-historical-smoke-test',action='store_true');args=ap.parse_args()
 entries=pd.read_csv(args.entries,dtype={'horseNumber':str}); missing=set(REQUIRED)-set(entries.columns)
 if missing:raise ValueError('Missing entry columns: '+', '.join(sorted(missing)))
 if entries.empty:raise ValueError('Empty entries')
 if any(x in entries.columns for x in ['finish','win','top3','result_finish']):raise ValueError('Result columns prohibited in entry file')
 if entries[REQUIRED].isna().any().any():raise ValueError('Missing required entry values')
 if not entries.course.eq('東京').all():raise ValueError('Frozen model currently supports Tokyo only')
 if not entries.surface.isin(['芝','ダート']).all():raise ValueError('Surface must be 芝 or ダート')
 entries['date']=pd.to_datetime(entries.date,errors='raise').dt.normalize()
 if entries.date.nunique()!=1:raise ValueError('One race date per invocation, to prevent accidental as-of mixing')
 race_date=entries.date.iloc[0]
 if args.as_of and pd.Timestamp(args.as_of)!=race_date:raise ValueError('--as-of must equal entry date')
 if not args.allow_historical_smoke_test and race_date<=pd.Timestamp('2026-11-28'):raise ValueError('Frozen model trained through 2026-11-28; use only future dates for real predictions')
 entries['race']=pd.to_numeric(entries.race,errors='raise').astype(int)
 entries['distance']=pd.to_numeric(entries.distance,errors='raise').astype(int)
 entries['horseNumber']=pd.to_numeric(entries.horseNumber,errors='raise').astype(int)
 start_times=pd.to_datetime(entries.scheduled_start_at,utc=True,errors='raise')
 if start_times.isna().any():raise ValueError('Invalid scheduled start time')
 if not args.allow_historical_smoke_test and (start_times<=pd.Timestamp.now(tz='UTC')).any():raise ValueError('Race already started: refuse retroactive pre-race prediction')
 if entries.duplicated(['date','course','race','horseNumber']).any():raise ValueError('Duplicate entry numbers')
 if entries.groupby(['date','course','race'])[['surface','distance']].nunique().gt(1).any().any():raise ValueError('Inconsistent surface or distance within race')
 if (entries.distance<=0).any() or (entries.horseNumber<=0).any():raise ValueError('Invalid distance/horse number')
 model_path=Path(args.model); model_blob=joblib.load(model_path); model=model_blob['model']; features=model_blob['features']
 hist=pd.read_csv(args.history);hist['date']=pd.to_datetime(hist.date,errors='raise').dt.normalize()
 hist=hist[(hist.date<race_date)&hist.finish.notna()].copy()
 hist['finish']=pd.to_numeric(hist.finish,errors='coerce');hist=hist[hist.finish.notna()]
 hist['win']=(hist.finish==1).astype(int);hist['top3']=(hist.finish<=3).astype(int)
 x=entries.copy()
 for entity in ['horse','jockey','trainer']:
  agg=hist.groupby(entity).agg(n=('win','size'),wins=('win','sum'),places=('top3','sum'),finish_sum=('finish','sum'))
  agg=agg.reindex(x[entity]).fillna(0)
  n=agg.n.to_numpy();x[entity+'_starts']=n
  x[entity+'_winrate']=(agg.wins.to_numpy()+1)/(n+12)
  x[entity+'_placerate']=(agg.places.to_numpy()+3)/(n+12)
  x[entity+'_meanfinish']=(agg.finish_sum.to_numpy()+40)/(n+5)
 for key,tag in [(['horse','surface'],'surface'),(['horse','course'],'course')]:
  agg=hist.groupby(key).agg(n=('win','size'),places=('top3','sum'))
  ids=pd.MultiIndex.from_frame(x[key]);z=agg.reindex(ids).fillna(0)
  n=z.n.to_numpy();x[tag+'_starts']=n;x[tag+'_placerate']=(z.places.to_numpy()+3)/(n+12)
 last=hist.groupby(['horse','date'],as_index=False).finish.mean().sort_values(['horse','date']).groupby('horse').tail(1).set_index('horse').finish
 x['last_finish']=x.horse.map(last)
 x['field_size']=x.groupby(['date','course','race']).horse.transform('size')
 x['surface_code']=(x.surface=='芝').astype(int)
 codes={v:i for i,v in enumerate(model_blob['course_categories'])};x['course_code']=x.course.map(codes)
 if x['course_code'].isna().any():raise ValueError('Unknown course code')
 raw=model.predict_proba(x[features].fillna(-1))[:,1];x['score']=raw
 keys=['date','course','race'];x['prob_raw']=x.score/x.groupby(keys).score.transform('sum')
 T=float(model_blob['temperature']);x['adjusted']=np.power(np.maximum(x.prob_raw,1e-15),1/T)
 x['prob_calibrated']=x.adjusted/x.groupby(keys).adjusted.transform('sum')
 x=x.sort_values(keys+['prob_raw','horseNumber'],ascending=[True,True,True,False,True]);x['pred_rank']=x.groupby(keys).cumcount()+1
 now=datetime.now(timezone.utc).isoformat();x['predicted_at']=now;x['model_sha256']=hashlib.sha256(model_path.read_bytes()).hexdigest()
 x['date']=x.date.dt.strftime('%Y-%m-%d');x['result_finish']='';x['result_checked_at']=''
 cols=['date','course','race','horseNumber','horse','scheduled_start_at','predicted_at','model_sha256','prob_raw','prob_calibrated','pred_rank','result_finish','result_checked_at']
 out=Path(args.out);out.parent.mkdir(parents=True,exist_ok=True)
 if out.exists():raise FileExistsError('Refusing to overwrite immutable prediction file: '+str(out))
 x[cols].to_csv(out,index=False,encoding='utf-8-sig');print(json.dumps({'output':str(out),'races':int(x.groupby(keys).ngroups),'horses':len(x),'prediction_utc':now,'sha256':hashlib.sha256(out.read_bytes()).hexdigest()},ensure_ascii=False))

if __name__=='__main__':main()
