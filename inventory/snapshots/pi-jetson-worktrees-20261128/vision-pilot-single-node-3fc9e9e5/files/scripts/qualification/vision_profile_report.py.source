# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline report from retained M1 measurements; standard library only."""
import argparse
from collections import defaultdict
from datetime import datetime,timezone
import html
import json
from pathlib import Path
from statistics import mean,median


def stats(values):
    values=sorted(v for v in values if v is not None)
    if not values:return dict(count=0,mean=None,p95=None,max=None,min=None)
    return dict(count=len(values),mean=mean(values),p95=values[min(len(values)-1,int(.95*(len(values)-1)))],
                max=values[-1],min=values[0])


def clean_interval(a,b,jobs,padding=3.):
    return all(b<j['spawnMonotonic']-1 or a>j.get('exitMonotonic',float('inf'))+padding for j in jobs)


def rate(timeline,jobs,camera=False):
    elapsed=0.;frames=0
    for a,b in zip(timeline,timeline[1:]):
        if clean_interval(a['at'],b['at'],jobs):
            elapsed+=b['at']-a['at'];frames+=1 if camera else b['frame']-a['frame']
    return dict(fps=frames/elapsed if elapsed else None,observedSeconds=elapsed,frames=frames)


def phase_summary(phase,observer):
    # A diagnostic's save/drain can overlap the following phase.
    jobs=observer['jobs']
    measured=[s for s in observer['samples'] if s['phase']==phase['phase'] and s['measurement']]
    clean=[s for s in measured if clean_interval(s['at']-1.5,s['at'],jobs)]
    groups=defaultdict(list)
    for s in clean:
        subtotal=defaultdict(float)
        for p in s['processes']:
            if p['cpuPercent'] is not None:subtotal[p['category']]+=p['cpuPercent']
        for k in ('carla','controller-vm','measurement','presenter','driving-control/gateway',
                  'window-server','remote-desktop','profiler','shared-docker/virtualization','background','product-helper'):
            groups[k].append(subtotal[k])
    background=defaultdict(list)
    for s in clean:
        for p in s['processes']:
            if p['category']=='background' and p['cpuPercent'] is not None:background[p['name']].append(p['cpuPercent'])
    per_core=[]
    if clean:
        for i in range(len(clean[0]['perCoreCpuPercent'])):
            per_core.append(stats([s['perCoreCpuPercent'][i] for s in clean]))
    components={k:stats(v) for k,v in groups.items()}
    if not any(p['category']=='window-server' for s in clean for p in s['processes']):
        components['window-server']=stats([])
    return dict(phase=phase['phase'],capture=phase['capture'],jpeg=phase['jpeg'],visible=phase['visible'],
        cleanWorld=rate(phase.get('worldTimeline',[]),jobs),cleanCamera=rate(phase.get('cameraTimeline',[]),jobs,True),
        allWorldFps=phase['worldFps'],allCameraFps=phase['cameraFps'],
        cleanSamples=len(clean),allSamples=len(measured),
        wholeCpu=stats([mean(s['perCoreCpuPercent']) for s in clean]),perCoreCpu=per_core,
        componentCpu=components,
        backgroundCpu={k:stats(v) for k,v in background.items()},
        maxCarlaThreadCpu=stats([max((t['cpuPercent'] or 0 for t in s['carlaThreads']),default=0) for s in clean]),
        availableGiB=stats([s['availableBytes']/2**30 for s in measured]),
        swapGiB=stats([s['swapBytes']/2**30 for s in measured]),
        observerMs=stats([s['observerSeconds']*1000 for s in measured]),
        cameraIntervalMs=phase['cameraIntervalMs'],jpegMs=phase['encodeMs'],decodeMs=phase['previewDecodeMs'],
        callbackMs=phase['callbackMs'],callbackToEncodedMs=phase['callbackToEncodedMs'],
        encodedMbps=phase['encodedMbps'],encodedBytes=phase['encodedBytes'],
        stale=phase['controllerStaleSamples'],controlSamples=len(phase['controllerSamples']),
        cleanStale=sum(not s['controller']['fresh'] for s in clean),
        movingSamples=phase['movingSamples'],distanceMetres=phase['distanceMetres'],
        rawQueue=phase['pendingRaw'],settingsUnchanged=phase['settingsUnchanged'])


def metal_history(root,observations,cameras):
    path=root/'carla-metal-timeline.json'
    if not path.exists():return dict(phases=[],processes=[])
    data=json.loads(path.read_bytes());pids={s['carlaPid'] for o in observations for s in o['samples'] if s.get('carlaPid')}
    processes=[p for p in data if p.get('Process')=='CarlaUnreal' and p.get('PID') in pids]
    result=[];plot=[]
    def stamp(s):return datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()
    for observer,camera in zip(observations,cameras):
        offset=median(s['wallUnixTime']-s['at']-s['observerSeconds'] for s in observer['samples'])
        for phase in camera['phases']:
            jobs=observer['jobs']
            start=phase['worldTimeline'][0]['at'];end=start+phase['measurementSeconds']
            for process in processes:
                for layer in process.get('Layers',[]):
                    rows=[]
                    for row in layer.get('Stats Timeline',[]):
                        a=stamp(row['Start Date'])-offset;b=stamp(row['End Date'])-offset
                        if a<start or b>end:continue
                        frame=row['Presented Frame Stats'];gpu=frame['On-GPU Walltime Stats']
                        plot.append(dict(at=a,phase=phase['phase'],measurement=True,gpuMs=gpu['Average (ms)']))
                        if clean_interval(a,b,jobs):rows.append(row)
                    seconds=sum(r['Time Active (sec)'] for r in rows)
                    count=sum(r['Presented Frame Stats']['Frame Count'] for r in rows)
                    def metric(name):
                        values=[r['Presented Frame Stats'][name] for r in rows];n=sum(v['Count'] for v in values)
                        return dict(meanMs=sum(v['Total (ms)'] for v in values)/n if n else None,
                                    maxMs=max((v['Max (ms)'] for v in values),default=None),count=n)
                    result.append(dict(phase=phase['phase'],pid=process['PID'],layer=layer['Layer ID'],
                        bins=len(rows),seconds=seconds,frames=count,presentedFps=count/seconds if seconds else None,
                        onGpu=metric('On-GPU Walltime Stats'),gpuEnvelope=metric('End-to-end Walltime Stats (GPU)'),
                        cpuEnvelope=metric('End-to-end Walltime Stats (CPU)'),drawableWait=metric('Next Drawable Wait Walltime Stats'),
                        completionDelay=metric('GPU Done-to-Completion Walltime Stats'),
                        commandBuffersPerFrame=sum(r['Presented Frame Stats']['Command Buffer Count'] for r in rows)/count if count else None,
                        frameGpuBudgetRatio=sum(r['Presented Frame Stats']['On-GPU Walltime Stats']['Total (ms)'] for r in rows)/1000/seconds if seconds else None))
    return dict(phases=result,processes=[dict(pid=p['PID'],resourceUsage=p.get('Resource Usage'),
                        configurations=[v for l in p.get('Layers',[]) for v in l.get('Configuration Timeline',[])]) for p in processes],
                plot=dict(samples=sorted(plot,key=lambda s:s['at']),jobs=[j for o in observations for j in o['jobs']]))


def fmt(value,digits=1):return '—' if value is None else f'{value:.{digits}f}'
def esc(value):return html.escape(str(value))


def table(headers,rows):
    return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+h+'</th>' for h in headers)+\
        '</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+str(v)+'</td>' for v in r)+'</tr>' for r in rows)+'</tbody></table></div>'


def chart(observer,title,field,limit,unit):
    samples=[s for s in observer['samples'] if s['measurement']]
    if not samples:return ''
    x0=samples[0]['at'];length=samples[-1]['at']-x0;w=1050;h=220;l=65;bottom=175
    def x(t):return l+(t-x0)/max(length,1)*(w-l-20)
    def y(v):return bottom-max(0,min(v,limit))/limit*135
    parts=[f'<h3>{esc(title)}</h3><svg viewBox="0 0 {w} {h}" role="img" aria-label="{esc(title)}">']
    for j in observer['jobs']:
        a=max(x0,j['spawnMonotonic']);b=min(samples[-1]['at'],j.get('exitMonotonic',samples[-1]['at']))
        if b>a:parts.append(f'<rect x="{x(a):.1f}" y="30" width="{x(b)-x(a):.1f}" height="145" fill="#d8dce8"/>')
    for v in (0,limit/2,limit):
        parts.append(f'<path d="M {l} {y(v):.1f} H {w-20}" stroke="#dce2ea"/><text x="4" y="{y(v)+4:.1f}">{fmt(v,0)}{unit}</text>')
    last=None
    for s in samples:
        if s['phase']!=last:
            last=s['phase'];parts.append(f'<text x="{x(s["at"]):.1f}" y="20" font-size="12">{esc(last)}</text>')
    points=' '.join(f'{x(s["at"]):.1f},{y(field(s)):.1f}' for s in samples)
    parts.append(f'<polyline points="{points}" fill="none" stroke="#176f9d" stroke-width="2"/>')
    for t in range(0,int(length)+1,60):parts.append(f'<text x="{x(x0+t):.1f}" y="202">{t}s</text>')
    parts.append('</svg>');return ''.join(parts)


def build(root):
    profiles=[];observations=[];traces=[];cameras=[]
    for name in ('profile-static','profile-motion'):
        camera=json.loads((root/(name+'-report.json')).read_bytes())
        observer=json.loads((root/(name+'-observer.json')).read_bytes())
        observations.append(observer);cameras.append(camera);profiles.extend(phase_summary(p,observer) for p in camera['phases'])
        exported=root/(name+'-export-summary.json')
        if exported.exists():traces.extend(json.loads(exported.read_bytes())['traces'])
    for tr in traces:
        duration=float(tr.get('summary',{}).get('duration') or 0)
        for t in tr['tables']:
            bounds=t.get('observedTimeRangeSeconds') or [None,None]
            span=bounds[1]-bounds[0] if None not in bounds else 0
            t['representativeCoverage']=bool(duration and span>=.8*duration)
            if t.get('busyPercent') is not None and not t['representativeCoverage']:
                t['logicalTraceUnionRatioDiagnosticOnly']=t.pop('busyPercent');t['busyPercent']=None
    campaign=json.loads((root/'report.json').read_bytes())
    final=json.loads((root/'final-state.json').read_bytes())
    history=metal_history(root,observations,cameras)
    summary=dict(generatedAt=datetime.now(timezone.utc).isoformat(),campaign=campaign,finalState=final,
                 profiles=profiles,traces=traces,metalHistory=history)
    (root/'analysis.json').write_text(json.dumps(summary,indent=2)+'\n')
    body=['''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CARLA M1 — CPU/GPU profiling</title><style>
body{font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#172a3c;background:#f1f5f8;margin:0}main{max-width:1220px;margin:32px auto;background:white;padding:36px;border-radius:16px}h1{font-size:32px;line-height:1.2}h2{margin-top:40px;border-bottom:1px solid #ddd;padding-bottom:8px}h3{margin-bottom:8px}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:10px;border-bottom:1px solid #dce2ea;text-align:left;vertical-align:top}th{background:#edf3f8}.scroll{overflow-x:auto}.note{padding:16px;background:#edf6fb;border-left:4px solid #176f9d}.warn{background:#fff5df;border-left:4px solid #bb861d;padding:16px}small{color:#526779}code{font-size:13px;overflow-wrap:anywhere}svg{width:100%;background:#fbfcfd;border:1px solid #e4e9ef}svg text{font:12px -apple-system,sans-serif;fill:#526779}.images{display:flex;gap:16px;flex-wrap:wrap}.images img{max-width:100%;width:520px}details{margin:16px 0}a{color:#126e9c}footer{margin-top:36px;color:#526779}</style><main>
<h1>CARLA на M1 Pro: CPU, GPU и камера</h1>
<p>Профилирование установленной сборки · 29 октября 2026 · Apple M1 Pro, 16 ГБ · Unreal Engine 5.5.4 / Metal SM5.</p>
<div class="note">Никаких оптимизаций или изменений установленного продукта: прежние бинарники, Low, 1280×720, FOV 50°, sensor_tick 0,1 с симуляции, обычные постэффекты; физика, владельцы и защита не менялись. JPEG 85. Это диагностика производительности, не новый E2E и не проверка AI.</div>''']
    findings_path=root/'findings.json'
    if findings_path.exists():
        findings=json.loads(findings_path.read_bytes());summary['findings']=findings
        body.append('<h2>Итог исследования</h2><div class="note">'+esc(findings['headline'])+'</div>')
        for item in findings['items']:
            body.append('<h3>'+esc(item['title'])+'</h3><p>'+esc(item['text'])+'</p>')
        body.append('<div class="warn">'+esc(findings['limits'])+'</div>')
    body.append('<h2>1. Сравнение режимов</h2><p>«Чистые» значения исключают запуск, запись, сохранение и отдельное CPU-сэмплирование Instruments, плюс защитный интервал. В таблице указано число оставшихся секундных наблюдений. Общая загрузка CPU: 100% = весь Mac; CPU CARLA: 100% = одно логическое ядро.</p>')
    body.append(table(['Режим','Чистых / всех отсчётов','Мир, FPS','Камера, FPS','CPU Mac, %','CPU CARLA, % одного ядра','Доступно RAM, минимум ГиБ','Stale чистые / все'],[
        [esc(p['phase']),f"{p['cleanSamples']} / {p['allSamples']}",fmt(p['cleanWorld']['fps'],2),fmt(p['cleanCamera']['fps'],2) if p['capture'] else '—',fmt(p['wholeCpu']['mean']),fmt(p['componentCpu']['carla']['mean']),fmt(p['availableGiB']['min'],2),f"{p['cleanStale']}/{p['cleanSamples']} · {p['stale']}/{p['controlSamples']}"] for p in profiles]))
    body.append('<p><small>P — одна неподвижная машина/точка наблюдения. D — непрерывный Autopilot: сцена и остановки различаются, поэтому это не точное покадровое сравнение. Stale приведён отдельно для чистых интервалов и для всех наблюдений; защита не ослаблялась.</small></p>')
    body.append('<h2>2. CPU по компонентам</h2>')
    components=['carla','controller-vm','measurement','presenter','driving-control/gateway','window-server','remote-desktop','shared-docker/virtualization','background','profiler']
    body.append(table(['Режим',*map(esc,components)],[[esc(p['phase']),*[fmt(p['componentCpu'][k]['mean']) for k in components]] for p in profiles]))
    body.append('<p><small>Сумма может быть выше 100%: шкала в ядрах, максимум 800% для восьми логических CPU. Категории — идентификация процессов, не разбиение CPU-времени по отдельным алгоритмам. Доступ к rusage ряда системных процессов ограничен: сумма доступных процессов не равна всей загрузке Mac. «Н/д» для WindowServer не означает нулевую нагрузку. Неактивные фоновые процессы ниже 0,25% не сохранялись; RSS процессов нельзя складывать как физическую память.</small></p>')
    body.append('<details><summary>Загрузка отдельных логических CPU — средняя / максимум, %</summary>')
    body.append(table(['Режим',*[f'CPU {i}' for i in range(8)],'Самый занятый поток CARLA, максимум %'],[
        [esc(p['phase']),*[fmt(c['mean'])+' / '+fmt(c['max']) for c in p['perCoreCpu']],fmt(p['maxCarlaThreadCpu']['max'])] for p in profiles]))
    body.append('</details><p>Оперативная память CPU и GPU общая. Запись Unreal «VRAM 12288 MB» — расчётный бюджет из 16 ГБ системной памяти, а не дополнительные 12 ГБ видеопамяти.</p>')
    for label,o in zip(('Неподвижная машина','Движение'),observations):
        body.append(chart(o,label+' — весь CPU',lambda s:mean(s['perCoreCpuPercent']),100,'%'))
        body.append(chart(o,label+' — доступная память',lambda s:s['availableBytes']/2**30,16,' GiB'))
    body.append('<p><small>Серые области — время работы инструментов записи/сэмплирования. Нагрузка этих интервалов не включена в «чистые» средние выше.</small></p>')
    body.append('<h2>3. GPU: исторические измерения Metal за весь прогон</h2><p>Использована штатная always-on телеметрия macOS 27 через metalperftrace, собранная после завершения прогона без нового запуска. PID проверен по наблюдениям. Полные секундные интервалы привязаны к фазам по UTC и очищены от окон Instruments. Это метрики представленного Metal-слоя Unreal, не отдельные измерения off-screen камеры.</p>')
    body.append(table(['Режим','Чистое покрытие, c / кадров','Unreal viewport FPS','GPU на кадр, среднее / max, мс','GPU envelope, среднее мс','Next drawable wait, мс','Command buffers / кадр','GPU / интервал кадра'],[
        [esc(p['phase']),fmt(p['seconds'],1)+' / '+str(p['frames']),fmt(p['presentedFps'],2),fmt(p['onGpu']['meanMs'])+' / '+fmt(p['onGpu']['maxMs']),fmt(p['gpuEnvelope']['meanMs']),fmt(p['drawableWait']['meanMs'],4),fmt(p['commandBuffersPerFrame'],1),fmt(p['frameGpuBudgetRatio']*100 if p['frameGpuBudgetRatio'] is not None else None)+'%'] for p in history['phases']]))
    body.append('<p><small>Последняя колонка — отношение измеренного GPU walltime к интервалам представленных кадров этого слоя. Это индикатор бюджета рендера, а не универсальный процент загрузки всех GPU-блоков/ALU; параллельная работа и off-screen команды не позволяют подменять одно другим. CPU envelope также включает ожидания и не равен занятому CPU-времени. Квантили отдельных кадров нельзя восстановить из секундных агрегатов — здесь показаны взвешенное среднее и сохранённый максимум.</small></p>')
    for process in history['processes']:
        usage=process.get('resourceUsage') or {};cpu=usage.get('CPU User Time (Seconds)',0)+usage.get('CPU Sys Time (Seconds)',0)
        pcpu=usage.get('CPU P-Core User Time (Seconds)',0)+usage.get('CPU P-Core Sys Time (Seconds)',0)
        body.append('<p>Последний системный resource-срез CARLA ('+esc(usage.get('Date',''))+'): physical footprint '+fmt(usage.get('Physical Footprint (MiB)',0)/1024,2)+' ГиБ; Metal allocated '+fmt(usage.get('Metal Device Allocated Size (MiB)',0)/1024,2)+' ГиБ. Это пересекающиеся показатели общей памяти, их нельзя складывать. Lifetime peak footprint '+fmt(usage.get('Peak Physical Footprint (MiB)',0)/1024,2)+' ГиБ включает запуск/загрузку, а не только измеренные фазы. Доля P-core в накопленном CPU-времени процесса '+fmt(pcpu/cpu*100 if cpu else None)+'%.</p>')
    body.append(chart(history['plot'],'Время GPU на представленный кадр Unreal (секундное среднее)',lambda s:s['gpuMs'],500,' ms'))
    body.append('<details><summary>Диагностические Instruments trace: ограниченное покрытие, не средняя загрузка</summary><p>Обычный набор аппаратных счётчиков и Shader Timeline выключены. Прямые ватт/частоты через powermetrics недоступны без root; права не расширялись.</p>')
    gpu_rows=[]
    for tr in traces:
        gpu=next((t for t in tr['tables'] if t['schema']=='metal-gpu-intervals'),None)
        duration=float(tr.get('summary',{}).get('duration') or 0)
        gpu_rows.append([esc(tr['phase']),fmt(duration,2),gpu['rows'] if gpu else '—','Непредставительно',
            fmt(gpu.get('processBusySeconds',{}).get('carla')) if gpu else '—',esc(gpu.get('observedTimeRangeSeconds')) if gpu else esc(tr.get('error','Нет таблицы'))])
    body.append(table(['Режим','Логическая шкала trace, c','Строк GPU','Средняя загрузка','CARLA, active c в хвосте','Диапазон GPU-событий, c'],gpu_rows))
    body.append('<div class="warn">Подробные события сохранились лишь в коротком хвосте логической 10-секундной шкалы. Деление этого хвоста на все 10 секунд дало бы ложные 0,4–2% GPU. Эти значения исключены из выводов; для сравнения используется непрерывная телеметрия Metal выше. Неатрибутированное драйвером GPU-время не присваивается CARLA догадкой.</div></details>')
    body.append('<h2>4. CPU-стеки и потоки Unreal</h2>')
    for tr in traces:
        cpu=next((t for t in tr['tables'] if t['schema']=='time-profile'),None)
        body.append('<details><summary>'+esc(tr['phase'])+' — CPU/Metal данные</summary>')
        if cpu:
            total=cpu['carlaWeight']
            body.append('<p>Короткий диагностический срез, не представительное распределение всей фазы. Диапазон CPU-сэмплов CARLA: '+esc(cpu.get('observedTimeRangeSeconds'))+' с; суммарный вес '+fmt(total/1e6)+' мс. Только исполнявшиеся потоки; блокировки нужно читать отдельно.</p>')
            body.append(table(['Поток','Доля CPU-сэмплов CARLA, %'],[[esc(k),fmt(v/total*100) if total else '—'] for k,v in cpu['carlaThreads'][:10]]))
            body.append(table(['Первый кадр экспортированного стека','Доля CPU-сэмплов CARLA, %'],[[esc(k[:220]),fmt(v/total*100) if total else '—'] for k,v in cpu['carlaFirstFrames'][:12]]))
        body.append('<pre><code>'+esc('\n'.join(tr.get('nativeSampleRelevantLines',[])[:35]))+'</code></pre></details>')
    body.append('<h2>5. Захват, JPEG, просмотр и влияние наблюдателя</h2>')
    body.append(table(['Режим','Интервал камеры p95, мс','JPEG p95, мс','Декодирование preview p95, мс','JPEG Мбит/с','Наблюдатель p95, мс / ~1 c','Raw заменено','Путь / движение, м'],[
        [esc(p['phase']),fmt(p['cameraIntervalMs']['p95']),fmt((p['jpegMs'] or {}).get('p95')),fmt(p['decodeMs']['p95']),fmt(p['encodedMbps'],2),fmt(p['observerMs']['p95']),p['rawQueue']['replaced'],fmt(p['distanceMetres'])] for p in profiles]))
    body.append('<p>Эти распределения включают время Instruments. Они не являются чистой разницей двух алгоритмов и не доказывают end-to-end задержку будущего AI. Частота sensor_tick задана в симуляционных секундах; в таблице — фактические кадры за реальные секунды.</p>')
    body.append('<h2>6. Реальные изображения</h2><div class="images">')
    for name in ('P1-visible-rgb.png','P3-visible-jpeg.jpg','D1-visible-jpeg.jpg'):
        if (root/name).exists():body.append('<figure><a href="'+esc(name)+'"><img src="'+esc(name)+'"></a><figcaption>'+esc(name)+'</figcaption></figure>')
    body.append('</div><h2>7. Состояние после прогона</h2><pre><code>'+esc(json.dumps(final,ensure_ascii=False,indent=2))+'</code></pre>')
    body.append('<p>Сценарий: '+esc(campaign['outcome'])+'; '+fmt(campaign['elapsedSeconds'])+' с с запуском и остановкой. Test, данные, зависимости и Docker сохранены. Исходные .trace и CPU-срезы остаются в приватной папке этого прогона на M1; компактные экспорты и JSON находятся рядом с отчётом.</p>')
    timing=root/'timing.json'
    if timing.exists():
        values=json.loads(timing.read_bytes());summary['timing']=values
        body.append('<details><summary>Время работы, включая подготовку и незавершённую первую попытку</summary><pre><code>'+esc(json.dumps(values,ensure_ascii=False,indent=2))+'</code></pre></details>')
    body.append('<h2>8. Методика и ограничения</h2><ul><li>Все живые измерения выполнялись только на M1, на его внутреннем SSD.</li><li>Чистые интервалы сравниваются отдельно от записи Instruments; прогрев 10 с, наблюдение 60 с на режим.</li><li>IOKit utilization сохранялся как непроверенный счётчик и не используется как достоверная загрузка GPU.</li><li>Реальная сцена/фоновые процессы/температура не являются детерминированным replay.</li><li>Аппаратные shader counters, абсолютная энергия, точные частоты и производительность будущих AI-моделей этим прогоном не установлены.</li></ul>')
    body.append('<p>Интерпретация инструментов: <a href="https://developer.apple.com/documentation/xcode/analyzing-the-performance-of-your-metal-app/">Apple — Metal performance analysis</a>. Все численные результаты выше — локальные измерения этого прогона, не паспортные показатели.</p><footer>Машиночитаемые данные: <a href="analysis.json">analysis.json</a>. Никакие решения об оптимизации автоматически не применены.</footer></main></html>')
    (root/'report.html').write_text(''.join(body))
    (root/'analysis.json').write_text(json.dumps(summary,indent=2)+'\n')
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args();build(a.root)
