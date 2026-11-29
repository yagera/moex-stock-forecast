import io,json,os,tempfile,unittest,urllib.error
from pathlib import Path
from unittest.mock import patch
import main,quality,configuration

class FinalChecks(unittest.TestCase):
 def test_config_invalid(self):
  c=json.loads(Path('config.json').read_text()); c['source']['attempts']=0
  with tempfile.NamedTemporaryFile(mode='w',suffix='.json') as f:
   json.dump(c,f); f.flush()
   with self.assertRaisesRegex(ValueError,'конфигурация'): configuration.load_config(f.name)
 def test_incomplete_page_rolls_back_source(self):
  with tempfile.TemporaryDirectory() as td,patch.object(main,'DB',os.path.join(td,'db')):
   row={'begin':'2024-01-03 00:00:00','end':'2024-01-03 23:59:59','open':200,'high':200,'low':200,'close':200,'value':20000,'volume':100}; payload=json.dumps({'candles':{'columns':list(row),'data':[list(row.values())]*500}}).encode()
   def fetch(url):
    if 'moex' not in url:return b'<rss/>'
    if 'start=0' in url:return payload
    raise TimeoutError('second page')
   with patch.object(main,'fetch',side_effect=fetch): self.assertFalse(main.update())
   c=main.db(); self.assertEqual(c.execute('select count(*) from candles').fetchone()[0],0); self.assertEqual(c.execute("select status from logs where source='moex'").fetchone()[0],'error');c.close()
 def test_retry_after(self):
  class Response:
   def __enter__(self):return self
   def __exit__(self,*args):pass
   def read(self):return b'ok'
  err=urllib.error.HTTPError('https://example.test',429,'limited',{'Retry-After':'2'},io.BytesIO())
  with patch('urllib.request.urlopen',side_effect=[err,Response()]),patch('time.sleep') as sleep:
   self.assertEqual(main.fetch('https://example.test'),b'ok');sleep.assert_called_once_with(2.0)
 def test_quality_invalid_not_silently_removed(self):
  rows=[{'begin':'2024-01-01','open':10,'high':11,'low':9,'close':10,'value':10,'volume':10},{'begin':'2024-01-02','open':10,'high':9,'low':11,'close':float('inf'),'value':10,'volume':0}]
  result=quality.audit(rows);self.assertEqual(result['invalid_records'],1);self.assertEqual(result['records'],2)
 def test_news_publication_alignment(self):
  from news_alignment import align_news
  rows=[{'begin':'2024-01-01 00:00:00','close':10},{'begin':'2024-01-02 00:00:00','close':20}]
  news=[('2024-01-03T00:15:00+03:00','ранняя'),('2024-01-03T00:45:00+03:00','поздняя')]
  result=align_news(news,rows)
  self.assertEqual(result['available_candle'].tolist(),['2024-01-01','2024-01-02'])
 def test_pipeline_stops_after_failed_update(self):
  import pipeline
  with patch.object(main,'update',return_value=False), patch.object(pipeline.lifecycle,'issue') as issue:
   with self.assertRaisesRegex(RuntimeError,'Загрузка'): pipeline.run('2026-11-30')
   issue.assert_not_called()
 def test_invalid_source_record_is_quarantined_and_fails(self):
  with tempfile.TemporaryDirectory() as td,patch.object(main,'DB',os.path.join(td,'db')):
   row={'begin':'2024-01-03 00:00:00','close':-1,'volume':100}
   payload=json.dumps({'candles':{'columns':list(row),'data':[list(row.values())]}}).encode()
   with patch.object(main,'fetch',side_effect=lambda url: payload if 'moex' in url else b'<rss/>'): self.assertFalse(main.update())
   c=main.db();self.assertEqual(c.execute('select count(*) from candles').fetchone()[0],0);self.assertEqual(c.execute('select count(*) from rejected_records').fetchone()[0],1);self.assertEqual(c.execute("select rejected from load_stats where source='moex'").fetchone()[0],1);c.close()
 def test_naive_news_timestamp_is_not_assumed(self):
  from news_alignment import align_news
  rows=[{'begin':'2024-01-01 00:00:00','close':10}]
  news=[('2024-01-03T00:15:00','без зоны')]
  self.assertTrue(align_news(news,rows).empty)
 def test_explanations_sum_for_both_targets_and_dates(self):
  import datetime as dt
  from local_explain import explain
  rows=[]
  for i in range(150):
   day=dt.date(2023,1,1)+dt.timedelta(days=i)
   rows.append({'begin':str(day)+' 00:00:00','close':100+i,'volume':1000+2*i})
  for target in ('close','volume'):
   for i in (130,145):
    day=str(dt.date(2023,1,1)+dt.timedelta(days=i))
    for model in ('naive','forest_10'):
     result=explain(rows,day,target,model)
     self.assertAlmostEqual(result['baseline']+sum(result['contributions'].values()),result['prediction'],places=7)
 def test_dashboard_opens_clean_empty_database(self):
  from streamlit.testing.v1 import AppTest
  with tempfile.TemporaryDirectory() as td, patch.object(main,'DB',os.path.join(td,'empty.sqlite3')):
   app=AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'dashboard.py')).run(timeout=60)
   self.assertEqual(len(app.exception),0)
   self.assertEqual(len(app.error),0)
