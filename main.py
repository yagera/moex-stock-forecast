import argparse, datetime as dt, json, math, re, sqlite3, ssl, time, urllib.request, xml.etree.ElementTree as ET
from html import unescape
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from configuration import load_config
import urllib.error
import warnings
from email.utils import parsedate_to_datetime as parse_http_date

CFG=load_config()
DB=CFG['storage']['database']
S=CFG['source']
MOEX=f"{S['moex_base'].rstrip('/')}/{S['board']}/securities/{S['instrument']}/candles.json"
CBR=S['cbr_url']

def db():
 c=sqlite3.connect(DB); c.executescript('''CREATE TABLE IF NOT EXISTS candles(day TEXT PRIMARY KEY, raw TEXT NOT NULL); CREATE TABLE IF NOT EXISTS news(id TEXT PRIMARY KEY, published TEXT, title TEXT, raw TEXT); CREATE TABLE IF NOT EXISTS logs(at TEXT, source TEXT, status TEXT, result TEXT); CREATE TABLE IF NOT EXISTS news_features(id TEXT PRIMARY KEY, words INTEGER, categories TEXT, published TEXT); CREATE TABLE IF NOT EXISTS load_stats(at TEXT,source TEXT,status TEXT,received INTEGER,added INTEGER,corrected INTEGER,rejected INTEGER,pending INTEGER,message TEXT); CREATE TABLE IF NOT EXISTS rejected_records(at TEXT,source TEXT,reason TEXT,raw TEXT);'''); return c

def fetch(url):
 for n in range(S['attempts']):
  try:
   context = ssl.create_default_context(cafile=str(Path(__file__).parent / CFG['storage']['moex_ca'])) if url.startswith(MOEX + '?') else ssl.create_default_context()
   with urllib.request.urlopen(url, timeout=S['timeout_seconds'], context=context) as r: return r.read()
  except (urllib.error.URLError, TimeoutError) as e:
   if isinstance(e, urllib.error.HTTPError) and e.code not in (429,500,502,503,504): raise
   if n+1==S['attempts']: raise
   delay=2**n
   if isinstance(e,urllib.error.HTTPError) and e.code==429 and e.headers.get('Retry-After'):
    value=e.headers['Retry-After']
    try: delay=max(0,float(value))
    except ValueError:
     try: delay=max(0,(parse_http_date(value)-dt.datetime.now(dt.timezone.utc)).total_seconds())
     except (ValueError,TypeError,OverflowError): pass
   time.sleep(min(delay,S['retry_cap_seconds']))

def update():
 c=db(); all_ok=True
 for source in ('moex','cbr'):
  started=dt.datetime.now(dt.timezone.utc).isoformat(); received=count=corrected=rejected=pending=0; rejected_details=[]
  try:
   c.execute('SAVEPOINT source_load')
   if source=='moex':
    last=c.execute('select max(day) from candles').fetchone()[0]; start=(dt.date.fromisoformat(last)-dt.timedelta(days=S['review_days'])).isoformat() if last else S['start_date']; offset=0; corrected=0; seen_pages=set()
    while True:
     url=f'{MOEX}?from={start}&interval=24&start={offset}'; obj=json.loads(fetch(url))['candles']; rows=[dict(zip(obj['columns'],r)) for r in obj['data']]; received+=len(rows)
     page_key=json.dumps(rows,sort_keys=True,ensure_ascii=False)
     if rows and page_key in seen_pages: raise ValueError('Источник повторил страницу; загрузка остановлена')
     if rows: seen_pages.add(page_key)
     for row in rows:
      reason=None
      try:
       day=dt.date.fromisoformat(row['begin'][:10]).isoformat()
       for field in ('open','high','low','close','value','volume'):
        value=row.get(field)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<=0: raise ValueError(f'{field}: недопустимое значение')
       if not (row['low']<=row['open']<=row['high'] and row['low']<=row['close']<=row['high']): raise ValueError('нарушен OHLC диапазон')
      except (KeyError,ValueError,TypeError) as e: reason=str(e)
      if reason:
       rejected+=1; rejected_details.append((started,source,reason,json.dumps(row,ensure_ascii=False))); continue
      if dt.datetime.combine(dt.date.fromisoformat(day)+dt.timedelta(days=1),dt.time(0,30),ZoneInfo('Europe/Moscow')) > dt.datetime.now(ZoneInfo('Europe/Moscow')):
       pending+=1; continue
      raw=json.dumps(row,ensure_ascii=False); previous=c.execute('select raw from candles where day=?',(day,)).fetchone()
      if previous is None: c.execute('insert into candles values (?,?)',(day,raw)); count+=1
      elif json.loads(previous[0])!=row: c.execute('update candles set raw=? where day=?',(raw,day)); corrected+=1
     if len(rows)<S['page_size']: break
     offset+=len(rows)
   else:
    root=ET.fromstring(fetch(CBR))
    for item in root.findall('.//item'):
     received+=1
     ident=item.findtext('guid') or item.findtext('link'); date=item.findtext('pubDate'); title=item.findtext('title')
     if not ident or not date:
      rejected+=1; rejected_details.append((started,source,'RSS: отсутствует идентификатор или дата',ET.tostring(item,encoding='unicode'))); continue
     if ident and date:
      parsed=parsedate_to_datetime(date)
      if parsed.tzinfo is None or parsed.utcoffset() is None: raise ValueError('RSS: время публикации без часового пояса')
      published=parsed.isoformat(); count+=c.execute('insert or ignore into news values (?,?,?,?)',(ident,published,title,ET.tostring(item,encoding='unicode'))).rowcount
      content=unescape(re.sub('<[^>]*>',' ',item.findtext('description') or '')); words=len(re.findall(r'\w+', (title or '')+' '+content)); categories=json.dumps([e.text for e in item.findall('category') if e.text],ensure_ascii=False)
      c.execute('insert or replace into news_features values (?,?,?,?)',(ident,words,categories,published))
   if rejected: raise ValueError(f'Отклонено некорректных записей: {rejected}')
   c.execute('RELEASE source_load'); status='ok'; result=f'Добавлено: {count}' + (f', исправлено: {corrected}' if source=='moex' else '')
  except Exception as e:
   c.execute('ROLLBACK TO source_load'); c.execute('RELEASE source_load'); c.executemany('insert into rejected_records values (?,?,?,?)',rejected_details); all_ok=False; status='error'; result=f'{type(e).__name__}: {e}; изменения источника отменены'
  c.execute('insert into logs values (?,?,?,?)',(started,source,status,result)); c.execute('insert into load_stats values (?,?,?,?,?,?,?,?,?)',(started,source,status,received,count if status=='ok' else 0,corrected if status=='ok' else 0,rejected,pending,result)); c.commit(); print(source,status,result)
 c.close()
 return all_ok

def features_for(rows, feature_config=None):
 import pandas as pd
 feature_config=feature_config or CFG['features']
 d=pd.DataFrame(rows); d['date']=pd.to_datetime(d['begin']); d=d.sort_values('date').reset_index(drop=True)
 for col in ['close','volume']:
  for lag in feature_config['lags']: d[f'{col}_lag{lag}']=d[col].shift(lag-1)
  window=feature_config['rolling_window']; d[f'{col}_mean{window}']=d[col].rolling(window).mean()
 d['weekday']=d.date.dt.day_of_week
 features=[x for x in d if '_lag' in x or '_mean' in x]+['weekday']
 d['next_close']=d.close.shift(-1); d['next_volume']=d.volume.shift(-1)
 return d, features

def train():
 import pandas as pd, numpy as np
 from sklearn.linear_model import Ridge
 from sklearn.pipeline import make_pipeline
 from sklearn.preprocessing import StandardScaler
 import hashlib
 from sklearn.ensemble import RandomForestRegressor
 from sklearn.metrics import mean_absolute_error, mean_squared_error
 c=db(); rows=[json.loads(x[0]) for x in c.execute('select raw from candles order by day')]
 last_status=c.execute("select status,result from logs where source='moex' order by rowid desc limit 1").fetchone(); c.close()
 if not last_status or last_status[0]!='ok': warnings.warn('Нет подтверждения успешной последней загрузки ISS: обучение может использовать устаревшие данные.')
 if rows: warnings.warn(f"Последняя свеча: {rows[-1]['begin'][:10]}; актуальность относительно торгового календаря автоматически не подтверждена.")
 warnings.warn('Тестовый период уже изучался: повторная оценка ретроспективная, а не новый независимый тест.')
 if len(rows)<100: raise SystemExit('Недостаточно реальных свечей: необходимо не менее 100. Выполните загрузку после настройки TLS.')
 d, features=features_for(rows)
 future=d.dropna(subset=features).iloc[[-1]]; d=d.dropna(subset=features+['next_close','next_volume']); split=int(len(d)*CFG['validation']['train_fraction']); out={}
 snapshot=json.dumps(rows,sort_keys=True,ensure_ascii=False); version=hashlib.sha256(snapshot.encode()).hexdigest(); art=Path(CFG['storage']['artifacts']); (art/'snapshots').mkdir(parents=True,exist_ok=True); snapshot_path=art/'snapshots'/f'{version}.json'; snapshot_path.write_text(snapshot) if not snapshot_path.exists() else None; (art/'experiments').mkdir(exist_ok=True)
 for target in ['close','volume']:
  y=d['next_'+target]; x=d[features]; trainx,testx=x.iloc[:split],x.iloc[split:]; trainy,testy=y.iloc[:split],y.iloc[split:]; val=int(len(trainx)*(1-CFG['validation']['validation_fraction_of_train']))
  configs={'naive':None}
  for alpha in CFG['models']['ridge_alphas']: configs[f'ridge_{alpha}']=make_pipeline(StandardScaler(),Ridge(alpha=alpha))
  for leaf in CFG['models']['forest_leaf_sizes']: configs[f'forest_{leaf}']=RandomForestRegressor(n_estimators=CFG['models']['forest_trees'],min_samples_leaf=leaf,random_state=CFG['models']['seed'],n_jobs=-1)
  experiments={}
  for name,model in configs.items():
   if model is None: pred=trainx[target+'_lag1'].iloc[val:]
   else: model.fit(trainx.iloc[:val],trainy.iloc[:val]); pred=model.predict(trainx.iloc[val:])
   experiments[name]={'validation_mae':float(mean_absolute_error(trainy.iloc[val:],pred)), 'validation_rmse':float(np.sqrt(mean_squared_error(trainy.iloc[val:],pred)))}
   experiment_config={'feature_config':CFG['features'],'forest_trees':CFG['models']['forest_trees'],'seed':CFG['models']['seed'],'train_fraction':CFG['validation']['train_fraction'],'validation_fraction_of_train':CFG['validation']['validation_fraction_of_train']}
   legacy_config={'feature_config':{'lags':[1,2,5,10],'rolling_window':5},'forest_trees':100,'seed':42,'train_fraction':0.8,'validation_fraction_of_train':0.2}
   suffix='' if experiment_config==legacy_config else '-'+hashlib.sha256(json.dumps(experiment_config,sort_keys=True).encode()).hexdigest()[:10]
   eid=f'{version[:16]}-{target}-{name}{suffix}'; record={'id':eid,'data_sha256':version,'target':target,'config':name,'seed':CFG['models']['seed'],'feature_config':CFG['features'],'forest_trees':CFG['models']['forest_trees'],'features':features,'train_start':str(d.date.iloc[0].date()),'validation_start':str(d.date.iloc[val].date()),'test_start':str(d.date.iloc[split].date()),'train_count':val,'validation_end':split,'metrics':experiments[name]}; ((art/'experiments'/f'{eid}.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)) if not (art/'experiments'/f'{eid}.json').exists() else None)
  best=min(experiments,key=lambda n:experiments[n]['validation_mae']); results={}
  for name in ['naive', min((n for n in configs if n.startswith('ridge_')),key=lambda n:experiments[n]['validation_mae']), min((n for n in configs if n.startswith('forest_')),key=lambda n:experiments[n]['validation_mae'])]:
   model=configs[name]
   if model is None: pred=testx[target+'_lag1']; forecast=float(future[target+'_lag1'].iloc[0])
   else:
    model.fit(trainx,trainy); pred=model.predict(testx); model.fit(x,y); forecast=float(model.predict(future[features])[0])
   results[name]={'mae':float(mean_absolute_error(testy,pred)),'rmse':float(np.sqrt(mean_squared_error(testy,pred))),'forecast':forecast}
  out[target]={'selected':best,'experiments':experiments,'test':results}
 (art/'results.json').write_text(json.dumps({'data_sha256':version,'seed':CFG['models']['seed'],'last_day':str(future.date.iloc[0].date()),'test_start_feature_date':str(d.date.iloc[split].date()),'models':out},ensure_ascii=False,indent=2))
 print(json.dumps(out,ensure_ascii=False,indent=2))

def replay(eid):
 import hashlib
 import numpy as np
 from sklearn.linear_model import Ridge
 from sklearn.preprocessing import StandardScaler
 from sklearn.pipeline import make_pipeline
 from sklearn.ensemble import RandomForestRegressor
 from sklearn.metrics import mean_absolute_error, mean_squared_error
 art=Path(CFG['storage']['artifacts']); path=art/'experiments' / (eid+'.json')
 if path.parent.resolve()!=(art/'experiments').resolve() or not path.is_file(): raise SystemExit('Эксперимент не найден')
 rec=json.loads(path.read_text()); snapshot_path=art/'snapshots'/(rec['data_sha256']+'.json')
 if not snapshot_path.is_file(): raise SystemExit(f'Снимок не найден: {snapshot_path}')
 raw=snapshot_path.read_text()
 if hashlib.sha256(raw.encode()).hexdigest()!=rec['data_sha256']: raise SystemExit('Хеш снимка не совпадает')
 d,features=features_for(json.loads(raw),rec.get('feature_config',{'lags':[1,2,5,10],'rolling_window':5})); d=d.dropna(subset=features+['next_close','next_volume']); n=rec['train_count']; end=rec['validation_end']; x=d[features]; y=d['next_'+rec['target']]; name=rec['config']
 if features!=rec['features']: raise SystemExit('Состав признаков изменился')
 if name=='naive': pred=x[rec['target']+'_lag1'].iloc[n:end]
 else:
  model=make_pipeline(StandardScaler(),Ridge(alpha=float(name.split('_')[1]))) if name.startswith('ridge') else RandomForestRegressor(n_estimators=rec.get('forest_trees',100),min_samples_leaf=int(name.split('_')[1]),random_state=rec['seed'],n_jobs=-1)
  model.fit(x.iloc[:n],y.iloc[:n]); pred=model.predict(x.iloc[n:end])
 actual={'validation_mae':float(mean_absolute_error(y.iloc[n:end],pred)),'validation_rmse':float(np.sqrt(mean_squared_error(y.iloc[n:end],pred)))}
 ok=all(np.isclose(actual[k],rec['metrics'][k],rtol=1e-10,atol=1e-8) for k in actual); print(json.dumps({'id':eid,'match':bool(ok),'metrics':actual},ensure_ascii=False));
 if not ok: raise SystemExit(1)

if __name__=='__main__':
 p=argparse.ArgumentParser(); p.add_argument('command',choices=['update','train','replay']); p.add_argument('experiment_id',nargs='?'); a=p.parse_args()
 if a.command=='replay':
  if not a.experiment_id: p.error('replay requires experiment_id')
  replay(a.experiment_id)
 elif a.command=='update':
  if not update(): raise SystemExit(1)
 else: train()
