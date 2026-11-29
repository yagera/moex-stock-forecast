"""Учебный журнал выпущенных наивных прогнозов и сверка с фактами."""
import argparse, datetime as dt, json, sqlite3
from zoneinfo import ZoneInfo
import main

TZ=ZoneInfo('Europe/Moscow')
def tables(c):
 c.executescript('''CREATE TABLE IF NOT EXISTS issued_forecasts(id INTEGER PRIMARY KEY, issued_at TEXT NOT NULL, target_date TEXT NOT NULL, feature_date TEXT NOT NULL, target TEXT NOT NULL, model TEXT NOT NULL, prediction REAL NOT NULL, UNIQUE(target_date,target,model));
 CREATE TABLE IF NOT EXISTS monitoring_runs(id INTEGER PRIMARY KEY, checked_at TEXT NOT NULL, result TEXT NOT NULL);''')

def issue(target_date):
 target=dt.date.fromisoformat(target_date); now=dt.datetime.now(TZ)
 if target<=now.date(): raise ValueError('Целевая дата должна быть позже сегодняшней московской даты; используйте проверенный календарь.')
 c=main.db(); tables(c); item=c.execute('select day,raw from candles order by day desc limit 1').fetchone()
 if not item: raise ValueError('Нет завершённой свечи')
 date,row=item[0],json.loads(item[1]);
 if dt.date.fromisoformat(date)>=target: raise ValueError('Свеча должна предшествовать целевой дате')
 for key in ('close','volume'):
  c.execute('insert or ignore into issued_forecasts(issued_at,target_date,feature_date,target,model,prediction) values (?,?,?,?,?,?)',(now.isoformat(),target_date,date,key,'naive',row[key]))
 c.commit(); c.close(); print('Записаны наивные прогнозы. Убедитесь, что указана ближайшая торговая дата.')

def inspect():
 c=main.db(); tables(c); rows=c.execute('select f.target,f.target_date,f.prediction,c.raw from issued_forecasts f left join candles c on c.day=f.target_date').fetchall(); errors={'close':[],'volume':[]}
 for target,date,pred,raw in rows:
  if raw is not None: errors[target].append(abs(pred-json.loads(raw)[target]))
 r={'checked_at':dt.datetime.now(TZ).isoformat(),'forecast_count':len(rows),'actual_count':sum(map(len,errors.values())),'mae':{k:(sum(v)/len(v) if v else None) for k,v in errors.items()},'status':'ожидание фактических данных' if not any(errors.values()) else 'факты сопоставлены; данных недостаточно для надёжного вывода', 'note':'Только сохранённые наивные прогнозы; пороги, drift и автоматическое переобучение не реализованы.'}
 c.execute('insert into monitoring_runs(checked_at,result) values (?,?)',(r['checked_at'],json.dumps(r,ensure_ascii=False))); c.commit(); c.close(); print(json.dumps(r,ensure_ascii=False,indent=2)); return r
if __name__=='__main__':
 p=argparse.ArgumentParser(); p.add_argument('command',choices=['issue','check']); p.add_argument('target_date',nargs='?'); a=p.parse_args()
 if a.command=='check': inspect()
 elif not a.target_date: p.error('issue требует дату целевой торговой сессии YYYY-MM-DD')
 else:
  try: issue(a.target_date)
  except ValueError as e: p.error(str(e))
