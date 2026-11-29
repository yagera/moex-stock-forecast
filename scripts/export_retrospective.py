"""Реконструкция уже исследованного теста; это не новая независимая проверка."""
import sys,json,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import main,numpy as np,pandas as pd
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error,mean_squared_error
p=Path('artifacts/snapshots/802656646d312a0038dcf12ca72cba500d042df98e9a6d574f77323af8e243f9.json'); raw=p.read_text(); assert hashlib.sha256(raw.encode()).hexdigest()==p.stem
f,cols=main.features_for(json.loads(raw),{'lags':[1,2,5,10],'rolling_window':5});f['target_date']=f.date.shift(-1);f=f.dropna(subset=cols+['next_close','next_volume','target_date']); split=int(len(f)*.8); output=[]; saved=json.loads(Path('artifacts/results_initial.json').read_text())
for target in ['close','volume']:
 for name,old in saved['models'][target]['test'].items():
  train=f.iloc[:split];test=f.iloc[split:]
  if name=='naive':pred=test[target+'_lag1'].to_numpy()
  else:
   model=make_pipeline(StandardScaler(),Ridge(alpha=float(name.split('_')[1]))) if name.startswith('ridge') else RandomForestRegressor(n_estimators=100,min_samples_leaf=int(name.split('_')[1]),random_state=42,n_jobs=-1)
   model.fit(train[cols],train['next_'+target]);pred=model.predict(test[cols])
  mae=float(mean_absolute_error(test['next_'+target],pred));rmse=float(np.sqrt(mean_squared_error(test['next_'+target],pred)))
  if not np.isclose(mae,old['mae'],rtol=1e-10,atol=1e-8) or not np.isclose(rmse,old['rmse'],rtol=1e-10,atol=1e-8): raise RuntimeError(f'Несовпадение с сохранённой оценкой {target} {name}')
  for (_,row),value in zip(test.iterrows(),pred):output.append({'target':target,'model':name,'feature_date':str(row.date.date()),'target_date':str(row.target_date.date()),'actual':row['next_'+target],'prediction':float(value),'absolute_error':abs(row['next_'+target]-value)})
pd.DataFrame(output).to_csv('artifacts/retrospective_predictions_local.csv',index=False)
print('Сохранена реконструкция ранее использованного теста, строк:',len(output))
