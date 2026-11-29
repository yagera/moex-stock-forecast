"""Связь фактически сохранённых публикаций со свечами, доступными к моменту публикации."""
import pandas as pd
from datetime import datetime

def align_news(news,rows):
 if not news or not rows:return pd.DataFrame(columns=['published','title','available_candle','close'])
 candles=pd.DataFrame(rows)[['begin','close']].copy()
 candles['available_at']=pd.to_datetime(candles['begin'].str[:10]).dt.tz_localize('Europe/Moscow')+pd.Timedelta(days=1,minutes=30)
 candles['available_candle']=candles['begin'].str[:10];candles=candles.sort_values('available_at')
 releases=pd.DataFrame(news,columns=['published','title'])
 def aware(value):
  try:
   d=datetime.fromisoformat(value);return d.tzinfo is not None and d.utcoffset() is not None
  except (TypeError,ValueError): return False
 releases=releases[releases['published'].map(aware)].copy()
 if releases.empty: return pd.DataFrame(columns=['published','title','available_candle','close'])
 releases['time']=pd.to_datetime(releases['published'],utc=True,errors='coerce').dt.tz_convert('Europe/Moscow');releases=releases.dropna(subset=['time']).sort_values('time')
 joined=pd.merge_asof(releases,candles,on=None,left_on='time',right_on='available_at',direction='backward')
 return joined[['published','title','available_candle','close']]
