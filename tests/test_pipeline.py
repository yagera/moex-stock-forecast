import datetime as dt
import json
import os
import tempfile
import unittest
from unittest.mock import patch
import main

class PipelineTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.old=main.DB; main.DB=os.path.join(self.tmp.name,'test.db')
 def tearDown(self):
  main.DB=self.old; self.tmp.cleanup()
 def test_ingestion_idempotent_and_failure_logged(self):
  row={'begin':'2024-01-03 00:00:00','end':'2024-01-03 23:59:59','open':250,'high':250,'low':250,'close':250,'value':300000,'volume':1200}
  payload=json.dumps({'candles':{'columns':list(row),'data':[list(row.values())]}}).encode()
  xml=b'<rss><channel><item><guid>x</guid><pubDate>Wed, 03 Jan 2024 12:00:00 +0300</pubDate><title>text</title></item></channel></rss>'
  with patch.object(main,'fetch',side_effect=lambda url: payload if 'moex' in url else xml): main.update(); main.update()
  c=main.db(); self.assertEqual(c.execute('select count(*) from candles').fetchone()[0],1); self.assertEqual(c.execute('select count(*) from news').fetchone()[0],1); c.close()
  with patch.object(main,'fetch',side_effect=TimeoutError('test')): main.update()
  c=main.db(); self.assertEqual(c.execute("select count(*) from logs where status='error'").fetchone()[0],2); c.close()
 def test_pagination(self):
  cols=['begin','end','open','high','low','close','value','volume']
  rows=[]
  for i in range(501):
   day=(dt.date(2020,1,1)+dt.timedelta(days=i)).isoformat(); rows.append([day+' 00:00:00',day+' 23:59:59',100,100,100,100,100000,1000])
  def fake(url):
   if 'moex' not in url: return b'<rss><channel/></rss>'
   start=500 if 'start=500' in url else 0
   return json.dumps({'candles':{'columns':cols,'data':rows[start:start+500]}}).encode()
  with patch.object(main,'fetch',side_effect=fake): main.update()
  c=main.db(); self.assertEqual(c.execute('select count(*) from candles').fetchone()[0],501); c.close()
if __name__=='__main__': unittest.main()

class LeakageTests(unittest.TestCase):
 def test_future_changes_do_not_change_earlier_features(self):
  rows=[]
  for i in range(50):
   day=(dt.date(2024,1,1)+dt.timedelta(days=i)).isoformat()
   rows.append({'begin':day+' 00:00:00','close':100+i,'volume':1000+i})
  earlier,cols=main.features_for(rows)
  changed=[dict(r) for r in rows]
  for row in changed[30:]: row['close']*=10; row['volume']*=10
  later,cols2=main.features_for(changed)
  import pandas as pd
  pd.testing.assert_frame_equal(earlier.loc[:29,cols],later.loc[:29,cols2])

class CorrectionTests(PipelineTests):
 def test_correction_without_duplicate(self):
  def payload(close):
   row={'begin':'2024-01-03 00:00:00','end':'2024-01-03 23:59:59','open':close,'high':close,'low':close,'close':close,'value':300000,'volume':1200}
   return json.dumps({'candles':{'columns':list(row),'data':[list(row.values())]}}).encode()
  with patch.object(main,'fetch',side_effect=lambda url: payload(250) if 'moex' in url else b'<rss/>'): main.update()
  with patch.object(main,'fetch',side_effect=lambda url: payload(260) if 'moex' in url else b'<rss/>'): main.update()
  c=main.db(); result=c.execute('select raw from candles').fetchall(); self.assertEqual(len(result),1); self.assertEqual(json.loads(result[0][0])['close'],260); c.close()

class ReplayErrors(unittest.TestCase):
 def test_missing_and_corrupt_snapshot(self):
  from pathlib import Path
  with tempfile.TemporaryDirectory() as td:
   old=os.getcwd(); os.chdir(td)
   try:
    Path('artifacts/experiments').mkdir(parents=True); Path('artifacts/snapshots').mkdir()
    with self.assertRaisesRegex(SystemExit,'Эксперимент не найден'): main.replay('missing')
    Path('artifacts/experiments/test.json').write_text(json.dumps({'data_sha256':'bad'}))
    with self.assertRaisesRegex(SystemExit,'Снимок не найден'): main.replay('test')
    Path('artifacts/snapshots/bad.json').write_text('[]')
    with self.assertRaisesRegex(SystemExit,'Хеш снимка не совпадает'): main.replay('test')
   finally: os.chdir(old)

class MonitorTests(unittest.TestCase):
 def test_matching_and_waiting(self):
  import monitor
  from unittest.mock import patch
  with tempfile.TemporaryDirectory() as td:
   with patch.object(main,'DB',os.path.join(td,'monitor.db')):
    c=main.db(); monitor.tables(c)
    c.execute("insert into issued_forecasts(issued_at,target_date,feature_date,target,model,prediction) values(?,?,?,?,?,?)",('2023-12-31T12:00:00+03:00','2024-01-03','2023-12-30','close','naive',100))
    c.commit(); c.close(); self.assertEqual(monitor.inspect()['actual_count'],0)
    c=main.db(); c.execute('insert into candles values (?,?)',('2024-01-03',json.dumps({'close':103}))); c.commit(); c.close()
    r=monitor.inspect(); self.assertEqual(r['actual_count'],1); self.assertEqual(r['mae']['close'],3)
