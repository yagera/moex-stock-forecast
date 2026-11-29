"""Конфигурация проекта: ошибка недопустимых параметров до запуска операций."""
import datetime as dt
import json
import os
from pathlib import Path

def load_config(path=None):
 path=Path(path or os.environ.get('MOEX_CONFIG','config.json'))
 try: c=json.loads(path.read_text(encoding='utf-8'))
 except (OSError, ValueError) as e: raise ValueError(f'Не удалось прочитать конфигурацию {path}: {e}') from e
 try:
  source=c['source']; model=c['models']; f=c['features']; v=c['validation']; m=c['monitoring']; store=c['storage']
  dt.date.fromisoformat(source['start_date']); dt.date.fromisoformat(v['historical_test_start']); dt.date.fromisoformat(v['historical_test_end'])
  if not all(isinstance(source[x],str) and source[x] for x in ('instrument','board','moex_base','cbr_url')): raise ValueError('пустые параметры источника')
  if not source['moex_base'].startswith('https://') or not source['cbr_url'].startswith('https://'): raise ValueError('источники должны использовать HTTPS')
  for key in ('timeout_seconds','attempts','retry_cap_seconds','review_days','page_size'):
   if not isinstance(source[key],int) or source[key]<1: raise ValueError(f'{key} должен быть положительным целым')
  if not f['lags'] or 1 not in f['lags'] or any(not isinstance(x,int) or x<1 for x in f['lags']) or not isinstance(f['rolling_window'],int) or f['rolling_window']<1: raise ValueError('недопустимые параметры признаков')
  if not 0<v['train_fraction']<1 or not 0<v['validation_fraction_of_train']<1 or v['historical_test_start']>v['historical_test_end']: raise ValueError('неверные границы выборок')
  if len(model['ridge_alphas'])==0 or len(model['forest_leaf_sizes'])==0 or any(not isinstance(x,(int,float)) or x<=0 for x in model['ridge_alphas']) or any(not isinstance(x,int) or x<=0 for x in model['forest_leaf_sizes']) or model['forest_trees']<1 or model['search_budget']<1+len(model['ridge_alphas'])+len(model['forest_leaf_sizes']): raise ValueError('неверные параметры моделей или бюджет')
  if not isinstance(model['seed'],int) or not isinstance(model['forest_trees'],int) or not isinstance(model['search_budget'],int): raise ValueError('seed и бюджет должны быть целыми')
  if any(not isinstance(m[x],int) or m[x]<1 for x in ('minimum_new','evaluation_size','minimum_facts')) or any(not isinstance(m[x],(int,float)) or m[x]<=0 for x in ('psi_threshold','mae_factor','release_mae_ratio','release_rmse_ratio')) or m['evaluation_size']>=m['minimum_new'] or m['release_mae_ratio']>1 or m['release_rmse_ratio']>1: raise ValueError('неверные параметры мониторинга')
  if any(not isinstance(store[x],str) or not store[x] for x in ('database','artifacts','moex_ca')): raise ValueError('пустой путь')
 except (KeyError,TypeError,ValueError) as e: raise ValueError(f'Неверная конфигурация {path}: {e}') from e
 return c
