"""Неразрушающая проверка свечей; аномалии помечаются, экстремальные даты не удаляются."""
import json, math, sqlite3
from collections import Counter
from datetime import date
from pathlib import Path
import pandas as pd
import main

def audit(rows):
 issues=[]; valid=[]; dates=[]; fields=('open','high','low','close','value','volume')
 for index,row in enumerate(rows):
  errors=[]
  try: day=date.fromisoformat(str(row.get('begin',''))[:10]); dates.append(day)
  except (ValueError,TypeError): day=None; errors.append('некорректная дата')
  for field in fields:
   x=row.get(field)
   if x is None: errors.append(field+': пропуск')
   elif isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x): errors.append(field+': нечисловое или бесконечное')
   elif x<=0: errors.append(field+': нулевое или отрицательное')
  if not errors:
   if not (row['low']<=row['open']<=row['high'] and row['low']<=row['close']<=row['high']): errors.append('некорректный диапазон OHLC')
  if errors: issues.append({'index':index,'date':str(day) if day else None,'reasons':errors})
  else: valid.append(row)
 counts=Counter(dates); duplicates=[str(k) for k,v in counts.items() if v>1]; gaps=[]
 for a,b in zip(sorted(set(dates)),sorted(set(dates))[1:]):
  if (b-a).days>7: gaps.append({'from':str(a),'to':str(b),'days':(b-a).days})
 anomalies=[]
 if valid:
  frame=pd.DataFrame(valid).sort_values('begin').copy()
  for field,threshold in [('close',0.20),('volume',5.0)]:
   change=frame[field]/frame[field].shift(1)
   mask=(change>1+threshold)|(change<1/(1+threshold))
   for i in frame.index[mask]: anomalies.append({'date':str(frame.loc[i,'begin'])[:10],'field':field,'ratio_to_previous':float(change.loc[i])})
 return {'records':len(rows),'valid_records':len(valid),'invalid_records':len(issues),'duplicate_dates':duplicates,'issues':issues,'first_date':str(min(dates)) if dates else None,'last_date':str(max(dates)) if dates else None,'weekend_records':sum(d.weekday()>=5 for d in dates),'gaps_over_7_days':gaps,'anomalies_flagged':anomalies,'calendar_coverage':'не подтверждена; пропущенные торговые даты нельзя определить по одним свечам','note':'Аномалии по порогам выявляются для проверки и не удаляются. Нулевые значения помечаются, автоматическая замена не применяется.'}

def main_cli():
 c=main.db(); rows=[json.loads(r[0]) for r in c.execute('select raw from candles order by day')]; c.close(); result=audit(rows); art=Path(main.CFG['storage']['artifacts']); art.mkdir(exist_ok=True); (art/'quality.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)); print(json.dumps({k:v for k,v in result.items() if k not in ('issues','anomalies_flagged')},ensure_ascii=False,indent=2)); print('анomalies:',len(result['anomalies_flagged']))
if __name__=='__main__': main_cli()
