"""Ретроспективное сравнение наборов только на прежнем валидационном участке."""
import hashlib,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np,pandas as pd
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error,mean_squared_error
import main
p=Path('artifacts/snapshots/802656646d312a0038dcf12ca72cba500d042df98e9a6d574f77323af8e243f9.json'); raw=p.read_text(); assert hashlib.sha256(raw.encode()).hexdigest()==p.stem
frame,features=main.features_for(json.loads(raw),{'lags':[1,2,5,10],'rolling_window':5});frame['target_date']=frame.date.shift(-1);frame=frame.dropna(subset=features+['next_close','next_volume','target_date']); split=int(len(frame)*.8);val=int(split*.8)
sets={'lags':[c for c in features if '_lag' in c], 'lags_windows':[c for c in features if '_lag' in c or '_mean' in c], 'lags_windows_weekday':features}
rows=[]
for target in ['close','volume']:
 for name,cols in sets.items():
  model=make_pipeline(StandardScaler(),Ridge(alpha=1));model.fit(frame[cols].iloc[:val],frame['next_'+target].iloc[:val]); pred=model.predict(frame[cols].iloc[val:split]); y=frame['next_'+target].iloc[val:split]
  rows.append({'target':target,'feature_set':name,'model':'ridge_1','feature_count':len(cols),'features':cols,'train_count':val,'validation_count':split-val,'train_feature_start':str(frame.date.iloc[0].date()),'train_feature_end':str(frame.date.iloc[val-1].date()),'validation_feature_start':str(frame.date.iloc[val].date()),'validation_feature_end':str(frame.date.iloc[split-1].date()),'validation_target_start':str(frame.target_date.iloc[val].date()),'validation_target_end':str(frame.target_date.iloc[split-1].date()),'mae':float(mean_absolute_error(y,pred)),'rmse':float(np.sqrt(mean_squared_error(y,pred)))})
out={'data_sha256':p.stem,'note':'Ретроспективный сравнительный анализ ранее использованного валидационного периода; итоговый тест не участвует, модель по этому исследованию не менялась.','results':rows};Path('artifacts/feature_study.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False,indent=2))
