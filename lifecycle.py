"""Локальный учебный реестр и мониторинг: контрольные данные только после версии."""
import argparse, datetime as dt, hashlib, json, uuid
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error
import main

M=main.CFG['monitoring']
MIN_NEW=M['minimum_new']
EVAL_SIZE=M['evaluation_size']
DRIFT_LIMIT=M['psi_threshold']
TEST_START=pd.Timestamp(main.CFG['validation']['historical_test_start'])
TEST_END=pd.Timestamp(main.CFG['validation']['historical_test_end'])
ERROR_FACTOR=M['mae_factor']
MIN_FACTS=M['minimum_facts']

def setup(c):
 c.executescript('''CREATE TABLE IF NOT EXISTS data_versions(sha256 TEXT PRIMARY KEY,raw TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS model_registry(id TEXT PRIMARY KEY,target TEXT NOT NULL,created TEXT NOT NULL,metadata TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS model_pointers(target TEXT PRIMARY KEY,active TEXT,previous TEXT);
 CREATE TABLE IF NOT EXISTS lifecycle_events(id INTEGER PRIMARY KEY,at TEXT NOT NULL,kind TEXT NOT NULL,details TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS lifecycle_forecasts(id INTEGER PRIMARY KEY,issued_at TEXT NOT NULL,target_date TEXT NOT NULL,feature_date TEXT NOT NULL,target TEXT NOT NULL,version TEXT NOT NULL,prediction REAL NOT NULL,UNIQUE(target_date,target,version));''')

def event(c,kind,obj):
 c.execute('insert into lifecycle_events(at,kind,details) values (?,?,?)',(dt.datetime.now(dt.timezone.utc).isoformat(),kind,json.dumps(obj,ensure_ascii=False)))

def records(c):
 rows=[json.loads(x[0]) for x in c.execute('select raw from candles order by day')]
 if len(rows)<120: raise ValueError('Не менее 120 свечей для реестра и признаков')
 frame,cols=main.features_for(rows); frame['target_date']=frame.date.shift(-1); frame=frame.dropna(subset=cols+['next_close','next_volume','target_date']).reset_index(drop=True)
 raw=json.dumps(rows,sort_keys=True,ensure_ascii=False); return frame,cols,hashlib.sha256(raw.encode()).hexdigest()

def save_data(c,sha):
 rows=[json.loads(x[0]) for x in c.execute('select raw from candles order by day')]
 raw=json.dumps(rows,sort_keys=True,ensure_ascii=False)
 if hashlib.sha256(raw.encode()).hexdigest()!=sha: raise ValueError('Данные изменились при сохранении версии')
 c.execute('insert or ignore into data_versions values (?,?)',(sha,raw))

def get_active(c,target):
 r=c.execute('select r.id,r.metadata from model_pointers p join model_registry r on r.id=p.active where p.target=?',(target,)).fetchone()
 if not r: raise ValueError('Нет активной версии: выполните init')
 return r[0],json.loads(r[1])

def initialise(c):
 setup(c); d,cols,version=records(c); save_data(c,version); latest=str(d.target_date.iloc[-1].date())
 for target in ('close','volume'):
  validation=d[d.target_date<TEST_START]
  val=validation.iloc[int(len(validation)*(1-main.CFG['validation']['validation_fraction_of_train'])):]
  baseline=float(mean_absolute_error(val['next_'+target],val[target+'_lag1'])) if len(val)>=10 else None
  existing=c.execute('select r.id,r.metadata from model_pointers p join model_registry r on r.id=p.active where p.target=?',(target,)).fetchone()
  if existing:
   old=json.loads(existing[1])
   if old.get('model')=='naive' and old.get('baseline_validation_mae') is None and baseline is not None and old.get('data_sha256')==version:
    old['baseline_validation_mae']=baseline; old['baseline_period']='pre-final-test validation'; c.execute('update model_registry set metadata=? where id=?',(json.dumps(old,ensure_ascii=False),existing[0])); event(c,'baseline',{'target':target,'id':existing[0],'validation_mae':baseline})
   continue
  ident='initial-'+target+'-'+version[:12]; meta={'target':target,'model':'naive','features':[target+'_lag1'],'parameters':{},'data_sha256':version,'train_start':str(d.date.iloc[0].date()),'train_end':latest,'evaluation_end':latest,'metrics':None,'baseline_validation_mae':baseline,'baseline_period':'pre-final-test validation','metrics_note':'Начальная версия; качество выпуска отдельно не проверялось.'}
  c.execute('insert into model_registry values (?,?,?,?)',(ident,target,dt.datetime.now(dt.timezone.utc).isoformat(),json.dumps(meta,ensure_ascii=False))); c.execute('insert into model_pointers values (?,?,NULL)',(target,ident)); event(c,'init',{'target':target,'id':ident})
 c.commit()

def predict(meta,df):
 if meta['model']=='naive': return df[meta['target']+'_lag1'].to_numpy(dtype=float)
 x=df[meta['features']].to_numpy(dtype=float); params=meta['parameters']; return ((x-np.array(params['mean']))/np.array(params['scale']))@np.array(params['coefficients'])+params['intercept']

def psi(reference,current):
 a=np.asarray(reference,dtype=float); b=np.asarray(current,dtype=float); edges=np.unique(np.quantile(a,np.linspace(0,1,6)))
 if len(edges)<3: return None
 edges[0]=-np.inf; edges[-1]=np.inf; pa=np.histogram(a,edges)[0]/len(a); pb=np.histogram(b,edges)[0]/len(b); pa=np.maximum(pa,1e-6); pb=np.maximum(pb,1e-6)
 return float(np.sum((pb-pa)*np.log(pb/pa)))

def decision_cutoff(c,target,meta):
 dates=[meta['train_end'],meta['evaluation_end']]
 for (raw,) in c.execute('select metadata from model_registry where target=?',(target,)):
  item=json.loads(raw)
  if item.get('model')=='ridge' and item.get('evaluation_end'): dates.append(item['evaluation_end'])
 return pd.Timestamp(max(dates))

def check(c,target):
 setup(c); ident,meta=get_active(c,target); d,cols,sha=records(c); cutoff=decision_cutoff(c,target,meta); reference=d[(d.target_date<=pd.Timestamp(meta['train_end'])) & ((d.target_date<TEST_START) | (d.date>TEST_END))].tail(252); new=d[d.date>cutoff]
 current=new.tail(30); drift={}
 if len(reference)>=50 and len(current)>=10:
  for col in ('close_lag1','volume_lag1'):
   value=psi(reference[col],current[col]); drift[col]=value
 matched=[]
 for pred,raw in c.execute('select f.prediction,c.raw from lifecycle_forecasts f join candles c on c.day=f.target_date where f.target=? and f.version=?',(target,ident)):
  matched.append(abs(float(pred)-float(json.loads(raw)[target])))
 mae=float(np.mean(matched)) if matched else None
 baseline=(meta.get('metrics') or {}).get('candidate_mae') or meta.get('baseline_validation_mae'); error_signal=bool(len(matched)>=MIN_FACTS and baseline is not None and mae>ERROR_FACTOR*baseline)
 drift_signal=any(v is not None and v>DRIFT_LIMIT for v in drift.values()); enough=len(new)>=MIN_NEW
 result={'target':target,'active':ident,'data_sha256':sha,'new_observations':len(new),'matched_forecasts':len(matched),'mae':mae,'error_status':'ожидание фактических данных' if not matched else ('недостаточно фактов или эталонной ошибки' if len(matched)<MIN_FACTS or baseline is None else 'рассчитано'),'psi':drift,'drift_signal':drift_signal,'error_signal':error_signal,'retrain':'рекомендовано' if enough and (drift_signal or error_signal) else ('ожидание новых наблюдений' if not enough else 'сигнал отсутствует'),'thresholds':{'psi':DRIFT_LIMIT,'mae_factor':ERROR_FACTOR,'minimum_facts':MIN_FACTS,'minimum_new':MIN_NEW},'note':'PSI — эвристический сигнал изменения распределения, не доказательство ухудшения точности.'}
 event(c,'monitor',result); c.commit(); return result

def candidate(c,target, require_signal=True):
 setup(c); active_id,active=get_active(c,target); d,cols,sha=records(c); cutoff=decision_cutoff(c,target,active); eligible=d[d.date>cutoff]
 state=check(c,target)
 if len(eligible)<MIN_NEW: raise ValueError(f'Недостаточно новых примеров: {len(eligible)}, требуется {MIN_NEW}')
 if require_signal and state['retrain']!='рекомендовано': raise ValueError('Переобучение не рекомендовано: сигнал отсутствует')
 evaluation=eligible.tail(EVAL_SIZE); first=evaluation.date.iloc[0]; train=d[d.target_date<first]
 if len(train)<100: raise ValueError('Недостаточно прошлых данных для обучения')
 # Исходный итоговый тест не используется ни при обучении кандидата, ни при выпуске.
 train=train[((train.date<TEST_START) & (train.target_date<TEST_START)) | (train.date>TEST_END)]
 if len(train)<100: raise ValueError('Недостаточно данных после исключения исходного теста')
 alpha=main.CFG['models']['ridge_alphas'][-1]; model=make_pipeline(StandardScaler(),Ridge(alpha=alpha)); model.fit(train[cols],train['next_'+target]); scaler,reg=model.steps[0][1],model.steps[1][1]; y=evaluation['next_'+target]
 params={'alpha':alpha,'mean':scaler.mean_.tolist(),'scale':scaler.scale_.tolist(),'coefficients':reg.coef_.tolist(),'intercept':float(reg.intercept_)}
 meta={'target':target,'model':'ridge','features':cols,'parameters':params,'data_sha256':sha,'train_start':str(train.date.iloc[0].date()),'train_end':str(train.target_date.iloc[-1].date()),'evaluation_start':str(evaluation.date.iloc[0].date()),'evaluation_end':str(evaluation.target_date.iloc[-1].date()),'compared_to':active_id,'excluded_periods':['2025-07-01/2026-11-27'],'seed':None}
 pred=predict(meta,evaluation); old=predict(active,evaluation); m={'candidate_mae':float(mean_absolute_error(y,pred)),'candidate_rmse':float(np.sqrt(mean_squared_error(y,pred))),'active_mae':float(mean_absolute_error(y,old)),'active_rmse':float(np.sqrt(mean_squared_error(y,old)))}; meta['metrics']=m
 accepted=m['candidate_mae'] <= M['release_mae_ratio']*m['active_mae'] and m['candidate_rmse']<=M['release_rmse_ratio']*m['active_rmse']; meta['accepted']=bool(accepted); save_data(c,sha); ident='candidate-'+target+'-'+uuid.uuid4().hex[:12]
 c.execute('insert into model_registry values (?,?,?,?)',(ident,target,dt.datetime.now(dt.timezone.utc).isoformat(),json.dumps(meta,ensure_ascii=False)))
 if accepted: c.execute('update model_pointers set previous=active,active=? where target=?',(ident,target))
 event(c,'candidate',{'id':ident,'accepted':bool(accepted),'metrics':m,'evaluation_start':meta['evaluation_start'],'evaluation_end':meta['evaluation_end']}); c.commit(); return ident,meta

def rollback(c,target):
 setup(c); r=c.execute('select active,previous from model_pointers where target=?',(target,)).fetchone()
 if not r or not r[1]: raise ValueError('Предыдущая версия отсутствует')
 c.execute('update model_pointers set active=?,previous=NULL where target=?',(r[1],target)); event(c,'rollback',{'target':target,'from':r[0],'to':r[1]}); c.commit()

def issue(c,target_date):
 from zoneinfo import ZoneInfo
 target_day=dt.date.fromisoformat(target_date); now=dt.datetime.now(ZoneInfo('Europe/Moscow'))
 if target_day<now.date(): raise ValueError('Целевая дата уже прошла; проверьте календарь и время сессии')
 rows=[json.loads(x[0]) for x in c.execute('select raw from candles order by day')]; frame,cols=main.features_for(rows); row=frame.dropna(subset=cols).iloc[[-1]]; day=row.date.iloc[0].date()
 if day>=target_day: raise ValueError('Дата свечи не предшествует целевой')
 if target_day==now.date() and now.time()>=dt.time(6,0): raise ValueError('Для текущей даты выпуск допускается только до 06:00 МСК; время начала сессии необходимо проверить')
 for target in ('close','volume'):
  ident,meta=get_active(c,target); value=float(predict(meta,row)[0]); c.execute('insert or ignore into lifecycle_forecasts(issued_at,target_date,feature_date,target,version,prediction) values (?,?,?,?,?,?)',(now.isoformat(),target_date,str(day),target,ident,value))
 event(c,'issue',{'target_date':target_date,'feature_date':str(day),'note':'Оператор проверяет следующую торговую дату'}); c.commit()

if __name__=='__main__':
 p=argparse.ArgumentParser(); p.add_argument('command',choices=['init','check','candidate','rollback','issue']); p.add_argument('--target',choices=['close','volume'],default='close'); p.add_argument('--date'); a=p.parse_args(); c=main.db()
 try:
  if a.command=='init': initialise(c); print('Начальные наивные версии созданы или уже существуют')
  elif a.command=='check': print(json.dumps(check(c,a.target),ensure_ascii=False,indent=2))
  elif a.command=='candidate': print(json.dumps(candidate(c,a.target),ensure_ascii=False,indent=2))
  elif a.command=='rollback': rollback(c,a.target); print('Откат выполнен')
  elif a.command=='issue':
   if not a.date: raise ValueError('Укажите --date YYYY-MM-DD')
   issue(c,a.date); print('Прогнозы активных версий сохранены')
 except ValueError as e: p.error(str(e))
 finally: c.close()
