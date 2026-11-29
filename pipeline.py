"""Полный управляемый проход; дата сессии подтверждается оператором."""
import argparse, datetime as dt, json, sys
from zoneinfo import ZoneInfo
from pathlib import Path
import main,quality,lifecycle

def run(target_date):
 if not main.update(): raise RuntimeError('Загрузка одного из источников завершилась ошибкой; выпуск и переобучение остановлены. См. logs/load_stats.')
 c=main.db(); rows=[json.loads(x[0]) for x in c.execute('select raw from candles order by day')]; check=quality.audit(rows); output=Path(main.CFG['storage']['artifacts']);output.mkdir(exist_ok=True)
 (output/'quality.json').write_text(json.dumps(check,ensure_ascii=False,indent=2))
 if not rows: raise RuntimeError('Нет свечей для прогноза и контроля качества.')
 if check['invalid_records'] or check['duplicate_dates']: raise RuntimeError('Обнаружены ошибки качества; выпуск остановлен, см. artifacts/quality.json')
 last_day=dt.date.fromisoformat(rows[-1]['begin'][:10]); today=dt.datetime.now(ZoneInfo('Europe/Moscow')).date(); print(f'Последняя свеча: {last_day}; отставание {max(0,(today-last_day).days)} календарных дней. Торговый календарь не подтверждён.')
 frame,cols=main.features_for(rows); complete=frame.dropna(subset=cols).copy(); complete.to_csv(output/'feature_view_local.csv',index=False)
 lifecycle.initialise(c)
 for name in ('close','volume'): print(json.dumps(lifecycle.check(c,name),ensure_ascii=False))
 if target_date:
  lifecycle.issue(c,target_date); print('Прогнозы активных версий сохранены. Оператор отвечает за проверку даты следующей сессии.')
 else: print('Прогноз не выпущен: укажите --date после проверки следующей торговой сессии.')
 c.close()
if __name__=='__main__':
 p=argparse.ArgumentParser(); p.add_argument('--date',help='дата следующей торговой сессии YYYY-MM-DD, проверенная оператором'); a=p.parse_args()
 try: run(a.date)
 except (ValueError,RuntimeError) as e: print('ОШИБКА:',e,file=sys.stderr);sys.exit(1)
