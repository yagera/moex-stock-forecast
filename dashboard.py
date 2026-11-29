import json, sqlite3, datetime as dt
from zoneinfo import ZoneInfo
import main
from pathlib import Path
import pandas as pd
import streamlit as st
st.title(f"{main.S['instrument']}: учебный прогноз")
st.warning('Учебный проект. Прогноз не является инвестиционной рекомендацией.')
c=main.db()
try:
 rows=c.execute('select raw from candles order by day').fetchall(); logs=pd.read_sql_query('select * from logs order by rowid desc limit 20',c)
 if rows:
  d=pd.DataFrame([json.loads(r[0]) for r in rows]); d['begin']=pd.to_datetime(d['begin']); indicator=st.selectbox('Показатель', ['close','volume'], format_func=lambda x:'Цена закрытия, руб.' if x=='close' else 'Объём, акции'); n=st.slider('Последних наблюдений',1,len(d),min(100,len(d))); st.metric('Последняя доступная свеча',str(d.begin.max().date())); st.caption(f"Календарных дней с последней свечи: {max(0,(dt.datetime.now(ZoneInfo('Europe/Moscow')).date()-d.begin.max().date()).days)}. Свежесть относительно расписания торгов автоматически не подтверждена."); st.line_chart(d.tail(n).set_index('begin')[indicator])
  st.caption('Следующий торговый день определяется по следующему фактическому наблюдению, включая выходные. Дата заранее не рассчитана.')
 else: st.info('Свечи отсутствуют. Выполните загрузку.'); indicator='close'
 p=Path(main.CFG['storage']['artifacts'])/'results.json'
 if p.exists() and rows:
  result=json.loads(p.read_text()); model=result['models'][indicator]; selected=model['selected']; st.subheader('Исследовательский прогноз по сохранённому эксперименту'); st.metric('Выбранная на валидации модель', selected); st.metric('Прогноз на следующую сессию',f"{model['test'][selected]['forecast']:,.2f}")
  st.caption(f"По данным на {result['last_day']}; выбранная модель дообучена на известных данных. Момент окончательной публикации свечи не подтверждён.")
  st.subheader('Каковы ошибки на отложенном периоде?'); st.dataframe(pd.DataFrame(model['test']).T.rename(columns={'mae':'MAE','rmse':'RMSE','forecast':'Прогноз'})); st.subheader('Как сравнивались конфигурации?'); st.dataframe(pd.DataFrame(model['experiments']).T)
 else: st.info('Результаты обучения отсутствуют.')
 ep=Path(main.CFG['storage']['artifacts'])/'explanations.json'
 if ep.exists() and rows:
  with st.expander('Диагностика леса (может отличаться от выбранной модели)'):
   explanation=json.loads(ep.read_text())[indicator]; st.caption(explanation['note']); st.write('Важность по структуре леса'); st.bar_chart(pd.Series(explanation['tree_importance'])); st.write('Перестановочная важность по половинам теста'); st.dataframe(pd.DataFrame({'первая':explanation['permutation_first_half'],'вторая':explanation['permutation_second_half']})); st.write('Объяснение отдельного прогноза леса'); st.json(explanation['local']); st.write('Частичная зависимость'); st.dataframe(pd.DataFrame(explanation['partial_dependence']))
 if rows:
  with st.expander('Объяснение прогноза на выбранную дату'):
   st.caption('Дата — последняя известная свеча; прогноз относится к следующей торговой сессии. Лес обучается только на более ранних данных. Это ретроспективная реконструкция, не архив выпущенных прогнозов.')
   selected_date=st.selectbox('Дата свечи',list(reversed(d.begin.dt.strftime('%Y-%m-%d').tolist())))
   kind=st.selectbox('Объясняемая модель',['naive','forest_10'])
   if st.button('Рассчитать объяснение'):
    try:
     from local_explain import explain
     explanation=explain([json.loads(r[0]) for r in rows],selected_date,indicator,kind)
     if p.exists() and kind!=result['models'][indicator]['selected']: st.warning('Объясняется исследовательская модель, отличная от выбранной по валидации.')
     st.json(explanation)
    except ValueError as e: st.info(str(e))
 st.subheader('Реестр версий и мониторинг')
 try:
  pointers=pd.read_sql_query('select target,active,previous from model_pointers',c)
  st.caption('Это контур выпуска lifecycle.py; приведённый выше прогноз исследования и версия в реестре могут отличаться. Текущие активные версии выводятся ниже.')
  st.dataframe(pointers)
  if rows:
   import lifecycle
   active_id, active_meta = lifecycle.get_active(c, indicator)
   frame, fcols = main.features_for([json.loads(r[0]) for r in rows])
   last=frame.dropna(subset=fcols).iloc[[-1]]
   st.metric('Текущий расчёт активной версии (следующая сессия)',f"{float(lifecycle.predict(active_meta,last)[0]):,.2f}")
   st.caption(f'Активная версия: {active_id}; дата свечи: {last.date.iloc[0].date()}. Расчёт ещё не означает сохранённый выпуск прогноза.')
  events=c.execute("select at,details from lifecycle_events where kind='monitor' order by id desc limit 20").fetchall()
  relevant=next((json.loads(value) for _,value in events if json.loads(value).get('target')==indicator),None)
  if relevant: st.json(relevant)
  else: st.info('Нет сохранённого результата мониторинга для показателя; запустите lifecycle.py check.')
  with st.expander('Версии моделей и журнал решений'):
   st.dataframe(pd.read_sql_query('select * from model_registry',c)); st.dataframe(pd.read_sql_query('select * from lifecycle_events order by id desc limit 30',c))
 except Exception: st.info('Реестр не инициализирован. Выполните lifecycle.py init.')
 st.subheader('Качество данных')
 qp=Path(main.CFG['storage']['artifacts'])/'quality.json'
 if qp.exists():
  q=json.loads(qp.read_text()); st.write({'наблюдений':q['records'],'ошибочных':q['invalid_records'],'дубликатов дат':len(q['duplicate_dates']),'выходных':q['weekend_records'],'аномалий отмечено':len(q['anomalies_flagged'])}); st.caption(q['calendar_coverage'])
 else: st.info('Отчёт качества не создан: выполните python quality.py')
 st.subheader('Публикации Банка России')
 st.caption('Сохранённая RSS-лента, история неполная. Даты и время сохранены с часовым поясом; новости не используются моделью.')
 try:
  news=pd.read_sql_query('select published,title from news order by published desc limit 100',c)
  if news.empty: st.info('Сохранённых публикаций нет.')
  else:
   from news_alignment import align_news
   if rows: st.dataframe(align_news(list(news.itertuples(index=False,name=None)),[json.loads(r[0]) for r in rows]))
   else: st.dataframe(news)
   st.caption('Для каждой публикации показана последняя свеча, доступная по правилу 00:30 следующего дня; это допущение, история новостей неполная. Пустые даты не означают отсутствия новостей.')
 except Exception as e: st.warning(f'Публикации недоступны: {e}')
 st.subheader('Состояние загрузок'); st.dataframe(logs)
 try: st.dataframe(pd.read_sql_query('select * from load_stats order by rowid desc limit 20',c))
 except sqlite3.OperationalError: pass
 if not logs.empty and (logs.groupby('source',sort=False).first()['status']=='error').any(): st.warning('Последняя загрузка одного из источников завершилась ошибкой.')
 st.caption('RSS обрабатывается отдельно и не используется при обучении: полнота исторических новостей не подтверждена. Реальное ухудшение модели не оценено. Сигнал PSI не доказывает ухудшение точности.')
except Exception as e: st.error(f'Данные недоступны: {e}. Сначала выполните python main.py update.')
finally: c.close()
