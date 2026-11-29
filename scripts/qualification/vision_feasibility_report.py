# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline feasibility report. Does not start a simulator or execute the product."""
import argparse
import html
import json
from pathlib import Path
from statistics import mean
import bisect

from vision_profile_report import phase_summary,metal_history,fmt,table


LABELS={
 'R00-no-camera':'Без камеры, исходное качество',
 'R01-reference':'720p, исходное качество',
 'R02-taa-history-100':'Только история TAA: 200 → 100%',
 'R03-fxaa':'FXAA вместо TAA',
 'R04-no-lumen':'Только отключение Lumen GI',
 'R05-cheaper-lumen':'Упрощённый Lumen + история TAA 100%',
 'R06-no-lumen-fxaa':'Без Lumen + FXAA',
 'R07-lit-fast':'Без Lumen + FXAA + skylight ×3',
 'R08-lit-fast-sky5':'То же, skylight ×5',
 'R09-lit-fast-view70':'То же, основной вид 70%; камера остаётся 720p',
 'R09b-texture-budget':'То же, экономия текстур/памяти; камера 720p',
 'R10-diagnostic-floor':'Диагностический минимум: вид 50%, камера 360p',
 'R11-reference-repeat':'Повтор исходного 720p',
 'R12-lit-fast-no-camera':'Быстрое освещение, без камеры',
 'T00-reference':'В движении: исходный 720p',
 'T01-cheaper-lumen':'В движении: упрощённый Lumen',
 'T02-lit-fast':'В движении: быстрое освещение, 720p — 180 с',
 'T03-lit-fast-view70':'В движении: основной вид 70%, камера 720p',
 'T03b-texture-budget':'В движении: бюджет текстур, камера 720p',
 'T03c-geometry-budget':'В движении: бюджет геометрии/LOD, камера 720p',
 'T03d-diagnostic-minimum-lit':'Диагностика в движении: минимальные материалы/эффекты, камера 720p',
 'T04-reference-repeat':'В движении: повтор исходного 720p',
 'T05-lit-fast-no-camera':'В движении: быстрое освещение, без камеры',
 'C0-reference-restored':'После перезапуска: исходное качество 720p',
 'C1-geometry-budget':'После перезапуска: экономия геометрии/текстур, 720p',
 'C2-geometry-no-camera':'После перезапуска: экономия геометрии, без камеры',
 'V0-reference-restored':'Контроль движения: исходное качество 720p',
 'V1-geometry-budget':'Контроль движения: геометрия/текстуры, 720p — 120 с',
 'V2-reference-restored-repeat':'Контроль движения: исходное качество, повтор',
 'Z0-metal-validation-off-reference':'Metal startup debug=0: исходный 720p',
 'Z1-metal-validation-off-geometry':'Metal startup debug=0: быстрый профиль, 720p',
 'W0-metal-validation-off-geometry':'Metal startup debug=0: быстрый профиль в движении, 120 с',
}


def qualify(row):
    capture=row['capture']
    checks=dict(cameraRate=(row['cleanCamera']['fps'] or 0)>=9.5,
        worldRate=(row['cleanWorld']['fps'] or 0)>=19,
        cameraP95=(row['cameraIntervalMs']['p95'] or float('inf'))<=150,
        freshFraction=row['cleanSamples']>0 and row['cleanStale']/row['cleanSamples']<=.01)
    applicable=capture and row['phase'].startswith(('T','V','W'))
    diagnostic='diagnostic' in row['phase']
    image_valid=row['phase'] not in ('T03d-diagnostic-minimum-lit','T04-reference-repeat','T05-lit-fast-no-camera')
    enough=row['cleanWorld']['observedSeconds']>=20
    return dict(applicable=applicable,checks=checks,
                numericPass=applicable and all(checks.values()) and enough and image_valid and not diagnostic,
                diagnosticOnly=diagnostic,enoughCleanEvidence=enough,
                imagePipelineValid=image_valid,
                imageModelValidity='NOT_PROVEN_BY_RATE_TEST')


def build(root,recovery=None,metal=None):
    root=Path(root);cameras=[];observers=[];rows=[]
    external=json.loads((root/'external-profiler-jobs.json').read_bytes()) if (root/'external-profiler-jobs.json').exists() else []
    inputs=[(root,name) for name in ('render-static','render-motion')]
    if recovery is not None:inputs += [(Path(recovery),name) for name in ('render-recovery-static','render-recovery-motion')]
    if metal is not None:inputs += [(Path(metal),name) for name in ('render-metal-static','render-metal-motion')]
    gpu_phases=[];gpu_processes=[]
    for source,name in inputs:
        camera=json.loads((source/(name+'-report.json')).read_bytes())
        observer=json.loads((source/(name+'-observer.json')).read_bytes())
        if name=='render-motion':observer=dict(observer,jobs=observer['jobs']+external)
        cameras.append(camera);observers.append(observer)
        for p in camera['phases']:
            row=phase_summary(p,observer)
            from vision_profile_report import clean_interval
            from vision_camera import distribution
            jobs=observer['jobs']
            timeline=p.get('cameraTimeline',[])
            row['cameraIntervalMsAll']=row['cameraIntervalMs']
            row['cameraIntervalMs']=distribution([(b['at']-a['at'])*1000 for a,b in zip(timeline,timeline[1:])
                 if clean_interval(a['at'],b['at'],jobs)])
            world=p.get('worldTimeline',[]);by_frame={r['frame']:r['at'] for r in world}
            # Observation-to-callback timing, not physical exposure latency:
            # the world observer itself polls after the true tick time.
            row['observedFrameToCallbackMs']=distribution([(r['at']-by_frame[r['frame']])*1000 for r in timeline
                 if r['frame'] in by_frame and r['at']>=by_frame[r['frame']] and
                 clean_interval(by_frame[r['frame']],r['at'],jobs)])
            row.update(label=LABELS.get(p['phase'],p['phase']),configuration=p['cameraConfiguration'],
                       sample=p.get('contentSample'),records=str(source))
            clean=[s for s in observer['samples'] if s['phase']==p['phase'] and s['measurement'] and
                   clean_interval(s['at']-1.5,s['at'],observer['jobs'])]
            row['cleanAvailableGiB']=min((s['availableBytes']/2**30 for s in clean),default=None)
            if row['sample']:
                row['sample']=dict(row['sample'],href=(row['sample']['file'] if source==root else
                                  '../'+source.name+'/'+row['sample']['file']))
            row['qualification']=qualify(row);rows.append(row)
        one=metal_history(source,[observer],[camera]);gpu_phases+=one['phases'];gpu_processes+=one['processes']
    gpu=dict(phases=gpu_phases,processes=gpu_processes)
    lookup={p['phase']:p for p in gpu['phases']}
    for row in rows:row['gpu']=lookup.get(row['phase'])
    findings=json.loads((root/'conclusions.json').read_bytes()) if (root/'conclusions.json').exists() else {}
    timing=json.loads((root/'report.json').read_bytes())
    campaigns=[dict(root=str(s),**json.loads((s/'report.json').read_bytes()))
               for s in dict.fromkeys(s for s,_ in inputs)]
    attempts=[]
    for name in ('render-feasibility-01','render-feasibility-02','render-feasibility-03','render-feasibility-06'):
        p=root.parent/name/'report.json'
        if p.is_file():attempts.append(dict(root=name,**json.loads(p.read_bytes())))
    trace_summary=(Path(recovery)/'render-recovery-motion-export-summary.json') if recovery else None
    traces=json.loads(trace_summary.read_bytes()) if trace_summary and trace_summary.is_file() else {}
    final_path=Path(metal)/'final-state.json' if metal else None
    final_state=json.loads(final_path.read_bytes()) if final_path and final_path.is_file() else None
    result=dict(findings=findings,rows=rows,gpu=gpu,campaign=timing,campaigns=campaigns,diagnosticAttempts=attempts,finalState=final_state,
                traceArchiveAnalysis=traces,
                criteria=dict(cameraWallFps=9.5,worldWallFps=19,cameraP95Ms=150,maxStaleFraction=.01),
                limitations=['Current rendered camera workload, not deployed Vision models',
                    'Motion phases are a continuous route, not identical traffic replay',
                    'GPU walltime is not ALU utilization; detailed trace coverage is validated separately',
                    'Memory availability does not measure bandwidth; no root clocks/power counters collected'])
    (root/'analysis.json').write_text(json.dumps(result,indent=2)+'\n')
    esc=lambda x:html.escape(str(x))
    body=['<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
      '<title>M1 — возможность оптимизации CARLA с камерой</title><style>',
      'body{font:16px/1.5 system-ui;background:#eef2f6;color:#172b3c;margin:0}main{max-width:1260px;margin:auto;padding:32px}',
      'section{background:white;padding:24px;border-radius:14px;margin:20px 0}h1{font-size:30px}h2{margin-top:0}',
      'table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:10px;border-bottom:1px solid #dce4ed;text-align:left}',
      'th{background:#eaf1f7;position:sticky;top:0}.scroll{overflow:auto}.muted{color:#52677a}',
      '.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:18px}figure{margin:0;border:1px solid #dce4ed;border-radius:10px;overflow:hidden}',
      'img{width:100%;display:block}figcaption{padding:12px}code{overflow-wrap:anywhere}.ok{color:#167a41}.bad{color:#ad3c23}</style><main>',
      '<h1>M1: можно ли получить приемлемую CARLA + камеру?</h1>',
      '<p class="muted">Измерения на выделенном M1 Pro, 16 ГиБ. Существующие Test, контроллер и UI; CARLA/Factory не пересобирались.</p>',
      '<section><h2>Вывод</h2><p>'+esc(findings.get('verdict','Сводный вывод ещё не зафиксирован.'))+'</p>']
    for item in findings.get('findings',[]):body.append('<p>'+esc(item)+'</p>')
    body+=['</section><section><h2>Короткая сводка</h2>']
    selected=[r for r in rows if r['phase'] in ('R01-reference','R07-lit-fast','C2-geometry-no-camera','T02-lit-fast','T03-lit-fast-view70','W0-metal-validation-off-geometry')]
    body+=[table(['Режим','Мир, кадр/с','Камера, кадр/с','Камера p95, мс','JPEG p95, мс','Доступно, ГиБ'],
            [[esc(r['label']),fmt(r['cleanWorld']['fps'],2),fmt(r['cleanCamera']['fps'],2) if r['capture'] else '—',
              fmt(r['cameraIntervalMs']['p95'],0),fmt((r['jpegMs'] or {}).get('p95'),1),fmt(r['cleanAvailableGiB'],2)] for r in selected]),'</section>']
    for key,title in (('causes','Почему свободные CPU/GPU не означают запас FPS'),
                      ('decisions','Практическое решение'),('validity','Какие результаты не приняты')):
        if findings.get(key):
            body+=['<section><h2>'+title+'</h2>']
            for item in findings[key]:body.append('<p>'+esc(item)+'</p>')
            body.append('</section>')
    resources=[r for r in rows if r['phase'] in ('R01-reference','R07-lit-fast','T02-lit-fast','W0-metal-validation-off-geometry')]
    body+=['<section><h2>CPU, память и обработка изображения</h2>',
      '<p>CPU всего Mac: 100% = весь восьмиядерный Mac. CPU отдельных процессов: 100% = одно логическое ядро; максимум 800%. Не смешивать эти шкалы. Это средние чистых наблюдений; CPU не равен времени ожидания кадра.</p>',
      table(['Режим','CPU Mac, %','CPU CARLA, % ядра','VM, % ядра','Измеритель, % ядра','Самый занятый поток CARLA, max % ядра','JPEG / decode p95, мс','RAM доступно, min ГиБ'],
        [[esc(r['label']),fmt(r['wholeCpu']['mean']),fmt(r['componentCpu']['carla']['mean']),
          fmt(r['componentCpu']['controller-vm']['mean']),fmt(r['componentCpu']['measurement']['mean']),
          fmt(r['maxCarlaThreadCpu']['max']),fmt((r['jpegMs'] or {}).get('p95'))+' / '+fmt((r['decodeMs'] or {}).get('p95')),
          fmt(r['cleanAvailableGiB'],2)] for r in resources]),
      '<p>CPU измерителя около 24–26% одного ядра, не всего Mac; постоянные средства наблюдения входят в нагрузку. Отдельные подробные профайлеры вынесены за измерения. Системный WindowServer и другие процессы могут быть недоступны для rusage: сумма доступных процессов не равна загрузке всей системы.</p>']
    for process in gpu['processes']:
        usage=process.get('resourceUsage') or {}
        if usage:
            body.append('<p>Системный resource-срез CARLA: footprint '+fmt(usage.get('Physical Footprint (MiB)',0)/1024,2)+
                ' ГиБ; Metal allocated '+fmt(usage.get('Metal Device Allocated Size (MiB)',0)/1024,2)+
                ' ГиБ; lifetime peak footprint '+fmt(usage.get('Peak Physical Footprint (MiB)',0)/1024,2)+
                ' ГиБ. Метрики пересекаются; не складывать. Peak включает загрузку сцены, не только steady state.</p>')
    body.append('</section>')
    if traces.get('traces'):
        body+=['<section><h2>Что показали настоящие GPU-трассы</h2>',
          '<p>Ниже только фактически сохранённые хвосты двух Metal System Trace. Показаны объединения Active-интервалов GPU-track по Vertex/Fragment/Compute, включая именованные энкодеры. Это не CPU-side lifetime, не ALU occupancy и не аппаратный limiter. Окна сняты отдельно от измерений FPS; их короткое покрытие не даёт средней загрузки за весь маршрут.</p>']
        details=[]
        for tr in traces['traces']:
            g=next((t for t in tr['tables'] if t['schema']=='metal-gpu-intervals'),{})
            span=g.get('coveredSpanSeconds') or 0;ch=g.get('channelUnionSeconds',{});passes=g.get('carlaPassGroupUnionSeconds',{})
            counters=[t for t in tr['tables'] if t['schema'] in ('gpu-counter-value','metal-gpu-counter-intervals','metal-gpu-counter-profile')]
            details.append([esc(tr['phase']),fmt(span,2)+' / '+str(tr.get('summary',{}).get('duration','—')),
                fmt(g.get('coveredSpanBusyPercent'),1)+'%',
                ' / '.join(fmt(ch.get(k,0)/span*100 if span else None,1)+'%' for k in ('Vertex','Fragment','Compute')),
                fmt(passes.get('BasePass'),2)+' / '+fmt(passes.get('PrePass'),2),
                esc(g.get('timingValid')),str(sum(t['rows'] for t in counters))])
        body+=[table(['Режим','Сохранено / логический trace, с','GPU active в сохранённом окне','Vertex / Fragment / Compute, % окна','BasePass / PrePass, active с','Времена валидны','Hardware counter rows'],details),
          '<p>Каналы и группы проходов перекрываются; их суммы не являются общим временем кадра. «GPU Execution» — только часть меток; исключение именованных BasePass/PrePass ошибочно показало бы почти пустой GPU. Экспорт исправлен и проверен unit-тестом. Оба архива завершены, временные домены проверены; аппаратные counter-таблицы пусты. Поэтому точный bandwidth/ALU/tiler limiter не объявляется установленным.</p></section>']
    body+=['<section><h2>Критерий, заданный до замеров</h2>',
      '<p>Камера 1280×720: не менее 9,5 кадра/с реального времени; мир — не менее 19 кадров/с при исходном шаге 0,05 с; p95 интервала камеры ≤150 мс; stale ≤1% независимых чтений состояния. Это инженерный ориентир около 10 Гц и реального времени, а не ранее утверждённое требование продукта.</p>',
      '<p>Не ослаблялись таймауты и защита. Не менялись физика, владелец tick, FOV и период камеры в симуляционном времени. Быстрая тёмная картинка не считается пригодной для Vision без отдельной оценки.</p></section>']
    for prefix,title in ((('R','C','Z'),'Неподвижная машина: разделение стоимости'),(('T','V','W'),'Движение: проверка практического результата')):
        selected=[r for r in rows if r['phase'].startswith(prefix)]
        data=[]
        for r in selected:
            g=r['gpu'] or {};q=r['qualification']
            verdict=('PASS по численным критериям' if q['numericPass'] else 'Цель не достигнута') if q['applicable'] else 'Диагностика'
            if q['applicable'] and not q['enoughCleanEvidence']:verdict='Недостаточно чистых данных'
            if q['diagnosticOnly']:verdict='Не принимается: диагностический режим'
            if not q['imagePipelineValid']:verdict='Исключено: fallback материалов; нужен перезапуск'
            data.append([esc(r['label']),fmt(r['cleanWorld']['fps'],2),fmt(r['cleanCamera']['fps'],2) if r['capture'] else '—',
                fmt(r['cameraIntervalMs']['p95'],0),fmt((g.get('onGpu') or {}).get('meanMs'),1),
                str(r['cleanStale'])+'/'+str(r['cleanSamples']),fmt(r['wholeCpu']['mean'],1)+'%',
                fmt(r['cleanAvailableGiB'],2) if q['enoughCleanEvidence'] else '—',esc(verdict)])
        body+=['<section><details><summary>'+title+' — все измерения</summary>',table(['Профиль','Мир, кадр/с','Камера, кадр/с','Камера p95, мс','GPU кадр, мс','Stale/чтения','CPU всего','Доступно, ГиБ','Результат'],data),'</details></section>']
    body+=['<section><h2>Изображения: исходный и быстрый профиль</h2><div class="grid">']
    for phase in ('R01-reference','R07-lit-fast','C1-geometry-budget'):
        row=next(r for r in rows if r['phase']==phase);sample=row['sample'];href=sample['href']
        body.append('<figure><a href="'+esc(href)+'"><img src="'+esc(href)+'" alt="'+esc(row['label'])+'"></a><figcaption>'+esc(row['label'])+'</figcaption></figure>')
    body+=['</div></section><section><details><summary>Все изображения, включая отклонённую диагностику</summary><p>Одинаковая геометрия в статических фазах; динамические участники и прогрев могут отличаться. Нажмите изображение, чтобы открыть исходный JPEG. Это не проверка точности моделей.</p><div class="grid">']
    for row in rows:
        sample=row.get('sample') or {};name=sample.get('file');href=sample.get('href')
        if name and (Path(row['records'])/name).is_file():
            body.append('<figure><a href="'+esc(href)+'"><img loading="lazy" src="'+esc(href)+'" alt="'+esc(row['label'])+'"></a><figcaption>'+esc(row['label'])+'<br>Камера: '+fmt(row['cleanCamera']['fps'],2)+' кадра/с</figcaption></figure>')
    body+=['</div></details></section><section><h2>Достоверность и границы</h2>',
      '<p>Значения runtime render-CVars считывались самим Unreal через CSV в его разрешённом App Sandbox и восстанавливались с обратным чтением. Для Metal startup debug отдельно проверен argv по контракту pinned source, не getter cached device. Окна работы подробных профайлеров исключены из чистых CPU/FPS, интервалов камеры и Metal-сводок. JPEG p95 сохраняет исходную статистику всей фазы. GPU-время получено из непрерывной Metal-телеметрии; это не процент загрузки всех вычислительных блоков.</p>',
      '<p>JPEG, просмотр, CPU, память, очереди и свежесть состояния измерены. Вывод об освещении опирается на независимое изменение параметров и повтор исходного профиля. Движение не является идентичным покадровым повтором сцены.</p>',
      '<p>AI inference, передача в Vision VM и итоговая точность моделей здесь не проверялись. Успех рендера не означает автоматический успех всей будущей Vision Lab.</p>',
      '<p>PASS кампании означает завершённые измерения и cleanup, а не достижение целевой производительности. Ни один допустимый профиль в движении не прошёл заданные численные критерии.</p>',
      '<p>Это не сквозной camera-to-display latency: временная оценка world-observer → callback не содержит всю задержку экспозиции/readback. Stale измеряется примерно раз в секунду и не доказывает свежесть каждого сообщения.</p>',
      table(['Кампания','Результат','Завершение подтверждено','Полное время, мин'],
            [[esc(Path(c['root']).name),esc(c['outcome']),esc(c['cleanupConfirmed']),fmt(c['elapsedSeconds']/60,2)] for c in campaigns]),
      '<details><summary>Неудачные попытки настройки измерителя, вне продуктовых результатов</summary>',
      table(['Попытка','Результат','Завершение подтверждено','Время, мин'],
            [[esc(c['root']),esc(c['outcome']),esc(c['cleanupConfirmed']),fmt(c['elapsedSeconds']/60,2)] for c in attempts]),'</details>',
      '<p>Время таблицы включает запуск и штатную остановку, но не всю подготовку инструментов и последующий анализ. Неудачные диагностические попытки перечислены отдельно; они не выдаются за замеры продукта.</p>',
      '<p><a href="analysis.json">Полные измерения JSON</a> · <a href="render-static-render-settings.json">Настройки и восстановление, статический прогон</a> · <a href="render-motion-render-settings.json">Настройки и восстановление, движение</a></p></section>']
    if final_state:
        body+=['<section><h2>Состояние после работы</h2><p>Повторная независимая проверка: собственных runtime/profiler-процессов '+str(len(final_state['runtimeProcesses']))+
          '; порты Presenter / Driving Control / CARLA закрыты: '+esc(not any(final_state['portsListening'].values()))+
          '; тот же Test сохранён: '+esc(final_state['testRetained'])+'; source: '+esc(final_state['sourceState'])+
          '. Данные, зависимости и установленный продукт сохранены; Docker Engine не останавливался.</p></section>']
    if findings.get('references'):
        body+=['<section><h2>Первичные источники и воспроизводимость</h2>']
        for ref in findings['references']:body.append('<p><a href="'+esc(ref['url'])+'">'+esc(ref['title'])+'</a> — '+esc(ref['use'])+'</p>')
        body+=['<p>Сценарии и отчётный генератор: feature-worktree vision-pilot-single-node/scripts/qualification/vision_*.py. Это диагностические инструменты; установленный продукт не патчился.</p></section>']
    body.append('</main></html>')
    (root/'report.html').write_text('\n'.join(body)+'\n')
    print(json.dumps(dict(report=str(root/'report.html'),phases=len(rows),movingPasses=[r['phase'] for r in rows if r['qualification']['applicable'] and r['qualification']['numericPass']])))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--recovery',type=Path);parser.add_argument('--metal',type=Path)
    args=parser.parse_args();build(args.root,args.recovery,args.metal)
