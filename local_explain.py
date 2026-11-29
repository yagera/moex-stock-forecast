"""Ретроспективное объяснение с обучением только на предшествующих фактах."""
import numpy as np
import main
from sklearn.ensemble import RandomForestRegressor

def explain(rows, feature_date, target, model_name):
 d, cols = main.features_for(rows)
 day = str(feature_date)
 matches=d[(d.date.dt.strftime('%Y-%m-%d')==day)].dropna(subset=cols)
 if matches.empty: raise ValueError('На выбранную дату нет свечи или недостаточно истории для признаков.')
 row=matches.iloc[[-1]]; previous=float(row[target+'_lag1'].iloc[0])
 if model_name=='naive': return {'model':'naive','baseline':0.0,'contributions':{target+'_lag1':previous},'prediction':previous,'note':'Наивная модель переносит значение выбранной свечи на следующий торговый день.'}
 candidates=d[(d.date<row.date.iloc[0])].dropna(subset=cols+['next_'+target])
 if len(candidates)<100: raise ValueError('Для обучения леса необходимо не менее 100 предыдущих примеров.')
 x=candidates[cols]; y=candidates['next_'+target]; model=RandomForestRegressor(n_estimators=100,min_samples_leaf=10,random_state=42,n_jobs=-1); model.fit(x,y)
 working=x.median().to_frame().T; base=float(model.predict(working)[0]); prior=base; contributions={}
 for col in cols:
  working[col]=row[col].iloc[0]; current=float(model.predict(working)[0]); contributions[col]=current-prior; prior=current
 predicted=float(model.predict(row[cols])[0])
 if not np.isclose(base+sum(contributions.values()),predicted,rtol=1e-10,atol=1e-8): raise ValueError('Ошибка согласования вкладов.')
 return {'model':'forest_10','training_end':str(candidates.date.iloc[-1].date()),'baseline':base,'contributions':contributions,'prediction':predicted,'note':'Ретроспективная модель обучена до даты признаков; последовательные вклады зависят от порядка и не являются причинными.'}
