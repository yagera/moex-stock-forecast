"""Диагностика леса на фиксированном снимке, независимо от выбранной модели."""
import json
from pathlib import Path
import numpy as np
from sklearn.ensemble import RandomForestRegressor
from sklearn.inspection import permutation_importance
import main

def run():
 result=json.loads(Path('artifacts/results.json').read_text()); rows=json.loads(Path('artifacts/snapshots',result['data_sha256']+'.json').read_text()); d,cols=main.features_for(rows); d=d.dropna(subset=cols+['next_close','next_volume']); split=int(len(d)*.8); x=d[cols]; output={}
 for target in ['close','volume']:
  y=d['next_'+target]; model=RandomForestRegressor(n_estimators=100,min_samples_leaf=10,random_state=42,n_jobs=-1); model.fit(x.iloc[:split],y.iloc[:split]); test=x.iloc[split:]; actual=y.iloc[split:]; half=len(test)//2
  def perm(xx,yy):
   return dict(zip(cols,permutation_importance(model,xx,yy,n_repeats=2,random_state=42,scoring='neg_mean_absolute_error',n_jobs=-1).importances_mean.tolist()))
  baseline=x.iloc[:split].median().to_frame().T; row=x.iloc[[-1]]; working=baseline.copy(); base=float(model.predict(working)[0]); previous=base; contributions={}
  for col in cols:
   working[col]=row[col].iloc[0]; now=float(model.predict(working)[0]); contributions[col]=now-previous; previous=now
  key=target+'_lag1'; values=np.quantile(x[key].iloc[:split],[.1,.3,.5,.7,.9]); curve=[]
  for value in values:
   sample=test.copy(); sample[key]=value; curve.append({'value':float(value),'mean_prediction':float(model.predict(sample).mean())})
  output[target]={'note':'Диагностика леса, не обязательно выбранной модели. Вклады зависят от порядка признаков; не причинная интерпретация.','tree_importance':dict(zip(cols,model.feature_importances_.tolist())),'permutation_first_half':perm(test.iloc[:half],actual.iloc[:half]),'permutation_second_half':perm(test.iloc[half:],actual.iloc[half:]),'local':{'feature_date':str(d.date.iloc[-1].date()),'baseline':base,'contributions':contributions,'prediction':previous},'partial_dependence_feature':key,'partial_dependence':curve}
 Path('artifacts/explanations.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)); print('Сохранено artifacts/explanations.json')

if __name__ == "__main__":
 run()
