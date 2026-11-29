import datetime as dt
import json,os,tempfile,unittest
from unittest.mock import patch
import main,lifecycle

class LifecycleTest(unittest.TestCase):
 def test_scenario(self):
  with tempfile.TemporaryDirectory() as td, patch.object(main,'DB',os.path.join(td,'test.sqlite3')):
   c=main.db()
   def add(start,end):
    for i in range(start,end):
     day=str(dt.date(2023,1,1)+dt.timedelta(days=i)); row={'begin':day+' 00:00:00','close':100+i*2,'volume':1000+i*10}; c.execute('insert into candles values (?,?)',(day,json.dumps(row)))
    c.commit()
   add(0,150); lifecycle.initialise(c); initial,_=lifecycle.get_active(c,'close'); state=lifecycle.check(c,'close'); self.assertEqual(state['error_status'],'ожидание фактических данных'); self.assertEqual(state['retrain'],'ожидание новых наблюдений')
   c.execute('insert into lifecycle_forecasts(issued_at,target_date,feature_date,target,version,prediction) values (?,?,?,?,?,?)',('2023-05-30T12:00:00+03:00','2023-05-31','2023-05-30','close',initial,10)); c.commit()
   self.assertEqual(lifecycle.check(c,'close')['matched_forecasts'],0)
   add(150,200); state=lifecycle.check(c,'close'); self.assertEqual(state['matched_forecasts'],1); self.assertIsNotNone(state['mae']); self.assertTrue(state['drift_signal']); self.assertEqual(state['retrain'],'рекомендовано')
   ident,meta=lifecycle.candidate(c,'close'); self.assertTrue(meta['accepted']); self.assertEqual(lifecycle.get_active(c,'close')[0],ident);
   rows=[json.loads(x[0]) for x in c.execute('select raw from candles order by day')]; f,cols=main.features_for(rows); row=f.dropna(subset=cols).iloc[[-1]]; after=float(lifecycle.predict(meta,row)[0]); old_meta=json.loads(c.execute('select metadata from model_registry where id=?',(initial,)).fetchone()[0]); before=float(lifecycle.predict(old_meta,row)[0]); self.assertNotAlmostEqual(after,before,places=5); self.assertGreater(meta['evaluation_start'], '2023-05-30'); lifecycle.rollback(c,'close'); self.assertEqual(lifecycle.get_active(c,'close')[0],initial)
   with self.assertRaisesRegex(ValueError,'Недостаточно новых'): lifecycle.candidate(c,'close')
   print('ТЕСТОВЫЙ СЦЕНАРИЙ:',json.dumps({'drift':state['psi'],'recommendation':state['retrain'],'candidate_accepted':meta['accepted'],'metrics':meta['metrics'],'release':ident,'rollback':initial},ensure_ascii=False))
   c.close()

 def test_repeat_rollback_cannot_restore_rejected_version(self):
  with tempfile.TemporaryDirectory() as td, patch.object(main,'DB',os.path.join(td,'test.sqlite3')):
   c=main.db(); lifecycle.setup(c)
   c.execute('insert into model_pointers values (?,?,?)',('close','new','old')); c.commit()
   lifecycle.rollback(c,'close')
   self.assertEqual(c.execute('select active,previous from model_pointers').fetchone(),('old',None))
   with self.assertRaisesRegex(ValueError,'Предыдущая версия отсутствует'): lifecycle.rollback(c,'close')
   c.close()

 def test_mae_alert_and_rejection_are_test_only(self):
  with tempfile.TemporaryDirectory() as td, patch.object(main,'DB',os.path.join(td,'test.sqlite3')):
   c=main.db()
   def add(i,value):
    day=str(dt.date(2023,1,1)+dt.timedelta(days=i)); c.execute('insert into candles values (?,?)',(day,json.dumps({'begin':day+' 00:00:00','close':value,'volume':1000+i})))
   for i in range(150): add(i,100+i*2)
   c.commit();lifecycle.initialise(c); ident,_=lifecycle.get_active(c,'close')
   for i in range(150,200):
    day=str(dt.date(2023,1,1)+dt.timedelta(days=i))
    if i<160: c.execute('insert into lifecycle_forecasts(issued_at,target_date,feature_date,target,version,prediction) values (?,?,?,?,?,?)',('2023-01-01T00:00:00+03:00',day,'2023-01-01','close',ident,1))
    add(i,500)
   c.commit();status=lifecycle.check(c,'close');self.assertEqual(status['matched_forecasts'],10);self.assertTrue(status['error_signal']); self.assertEqual(status['retrain'],'рекомендовано')
   candidate,meta=lifecycle.candidate(c,'close');self.assertFalse(meta['accepted']);self.assertEqual(lifecycle.get_active(c,'close')[0],ident)
   print('ТЕСТОВЫЙ MAE И ОТКЛОНЕНИЕ:',json.dumps({'error_signal':status['error_signal'],'mae':status['mae'],'accepted':meta['accepted'],'metrics':meta['metrics']},ensure_ascii=False));c.close()

 def test_today_before_session_is_allowed(self):
  real_datetime=dt.datetime
  class FixedDateTime(real_datetime):
   @classmethod
   def now(cls,tz=None): return cls(2026,11,29,0,45,tzinfo=tz)
  with tempfile.TemporaryDirectory() as td, patch.object(main,'DB',os.path.join(td,'test.sqlite3')):
   c=main.db()
   for i in range(150):
    day=dt.date(2026,7,1)+dt.timedelta(days=i); row={'begin':str(day)+' 00:00:00','close':100+i,'volume':1000+i}
    c.execute('insert into candles values (?,?)',(str(day),json.dumps(row)))
   c.commit();lifecycle.initialise(c)
   with patch.object(lifecycle.dt,'datetime',FixedDateTime): lifecycle.issue(c,'2026-11-29')
   self.assertEqual(c.execute('select count(*) from lifecycle_forecasts').fetchone()[0],2);c.close()
