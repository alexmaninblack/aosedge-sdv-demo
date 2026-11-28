# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline scene-ablation summary. No simulator launch or product mutation."""
import argparse
import html
import json
from pathlib import Path

from vision_profile_report import phase_summary,metal_history,fmt,table


LABELS={'S0-full-scene':'Полный город, неподвижно',
        'S1-without-buildings':'Без зданий, неподвижно',
        'S2-without-background':'Без зданий и фонового декора, неподвижно',
        'S3-reenabled-scene':'Объекты включены обратно, тот же процесс',
        'D0-full-scene':'Полный город, движение',
        'D1-without-background':'Без зданий и фонового декора, движение',
        'F0-fresh-process-baseline':'Полный город, новый процесс CARLA'}


def build(root):
    rows=[];observers=[];cameras=[];settings={};render={}
    for name in ('render-scene-static','render-scene-motion','render-scene-restored-static'):
        camera=json.loads((root/(name+'-report.json')).read_bytes())
        observer=json.loads((root/(name+'-observer.json')).read_bytes())
        settings[name]=json.loads((root/(name+'-scene-settings.json')).read_bytes())
        render[name]=json.loads((root/(name+'-render-settings.json')).read_bytes())
        cameras.append(camera);observers.append(observer)
        for phase in camera['phases']:
            r=phase_summary(phase,observer)
            r.update(label=LABELS[phase['phase']],sample=phase.get('contentSample'),
                scene=next(s for s in settings[name]['phases'] if s.get('phase')==phase['phase']))
            rows.append(r)
    history=metal_history(root,observers,cameras);gpu={}
    for g in history['phases']:
        # A fresh source has another PID. Empty rows for that PID must not
        # overwrite the previous process's actual measured phase.
        if g['bins']>gpu.get(g['phase'],{}).get('bins',0):gpu[g['phase']]=g
    for r in rows:r['gpu']=gpu.get(r['phase'])
    campaign=json.loads((root/'report.json').read_bytes())
    final=json.loads((root/'final-state.json').read_bytes())
    first=root.parent/'scene-geometry-01/report.json'
    initial=json.loads(first.read_bytes()) if first.is_file() else None
    source_versions={name:json.loads((root/(name+'-upload.result.json')).read_bytes())['facts']['sourceSha256']
                     for name in settings}
    x=dict(campaign=campaign,phases=rows,sceneSettings=settings,renderSettings=render,metal=history,finalState=final,
           initialToolingAttempt=initial,executedProbeSourceVersions=source_versions,
           criteria=dict(worldFps=19,cameraFps=9.5,cameraIntervalP95Ms=150),
           caveats=['Diagnostic object disable changes collision, not a product profile',
                    'Motion phases are continuous route, not identical-frame replay',
                    'Only a fresh owned process resets unreadable initial enabled flags',
                    'No AI inference or Vision VM delivery measured'])
    (root/'analysis.json').write_text(json.dumps(x,indent=2)+'\n')
    esc=lambda v:html.escape(str(v))
    body=['<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
      '<title>M1 — диагностика геометрии сцены</title><style>body{font:16px/1.55 system-ui;background:#eef2f6;color:#172b3c;margin:0}main{max-width:1200px;margin:auto;padding:30px}section{background:white;padding:24px;border-radius:12px;margin:18px 0}h1{font-size:30px}h2{margin-top:0}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:9px;border-bottom:1px solid #dce4ed;text-align:left}th{background:#edf3f8}.scroll{overflow:auto}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:16px}img{display:block;width:100%}figure{margin:0;border:1px solid #dce4ed;border-radius:8px;overflow:hidden}figcaption{padding:12px}code{overflow-wrap:anywhere}</style><main>',
      '<h1>M1: сколько стоит геометрия города?</h1><p>30 октября 2026 · M1 Pro, 16 ГиБ · только диагностический прогон.</p>',
      '<section><h2>Граница эксперимента</h2><p>Установленная CARLA и тот же Test; новых сборок нет. Во всех измерениях одинаковый быстрый профиль GEOMETRY_FAST, камера 1280×720 / FOV 50° / sensor_tick 0,1 с симуляции / JPEG 85. Sole tick owner и шаг мира 0,05 с не менялись. Presenter, CARLA и Driving Control видимы.</p>',
      '<p>Отключение объектов снимает их коллизии: это диагностический предел, НЕ готовый продуктовый режим. Дороги, разметка, транспорт, пешеходы, знаки и светофоры не входили в выбираемые группы. Все изменения ограничены процессом CARLA; в конце выполнен штатный перезапуск источника и контроль полного города.</p></section>']
    findings=root/'findings.json'
    if findings.is_file():
        f=json.loads(findings.read_bytes());body+=['<section><h2>Вывод</h2><p>'+esc(f['verdict'])+'</p>']
        for s in f['findings']:body.append('<p>'+esc(s)+'</p>')
        body.append('</section>')
    body+=['<section><h2>Измерения</h2>',table(['Режим','Мир, кадр/с','Камера, кадр/с','Камера p95, мс','Metal кадр, мс','CPU Mac, %','Stale / чтения'],[
      [esc(r['label']),fmt(r['cleanWorld']['fps'],2),fmt(r['cleanCamera']['fps'],2),fmt(r['cameraIntervalMs']['p95'],0),
       fmt(((r['gpu'] or {}).get('onGpu') or {}).get('meanMs')),fmt(r['wholeCpu']['mean']),str(r['cleanStale'])+'/'+str(r['cleanSamples'])] for r in rows]),
      '<p>Цель прежняя: мир ≥19 кадров/с, камера ≥9,5 кадров/с, p95 интервала ≤150 мс. Даже достижение этих чисел на пустом фоне не является приёмкой изображения или AI. Metal walltime не равен ALU occupancy; движение — не идентичный replay.</p></section>',
      '<section><h2>Проверка штатного управления слоями</h2><pre>'+esc(json.dumps(settings['render-scene-static']['layerCheck'],ensure_ascii=False,indent=2))+'</pre>',
      '<p>Отдельно записаны запросы unload/load и независимое изменение инвентаризации зданий. Успешный возврат API не считался доказательством выгрузки.</p></section>',
      '<section><h2>Какие объекты затронуты</h2>',table(['Фаза','Группы','Число объектов по меткам'],[
        [esc(r['phase']),esc(', '.join(r['scene']['groups']) or 'Нет'),esc(json.dumps(r['scene']['affectedCounts'],ensure_ascii=False))] for r in rows]),
      '<p>Для каждого перехода сохранены точные приватные object IDs, намерение до запроса и десять фиксированных collision-ray запросов. Каталог сам по себе не содержит enabled-флага; изображение и ray-результаты подтверждают эффект отдельно. Число записей — не число зданий и не число полигонов: среди них отдельные компоненты и экземпляры.</p>',
      '<p>Особенность retained CARLA: для отдельных ISM-экземпляров API перемещает модель и обнуляет масштаб, а не физически удаляет вершины из cooked-ресурса. Поэтому тест доказывает влияние видимого окружения, но не является точной оценкой выгоды удаления геометрии при cook. Смешанные владельцы с защищёнными метками не отключались целиком.</p></section>',
      '<section><h2>Реальные изображения камеры</h2><div class="grid">']
    for r in rows:
        s=r['sample'];name=s['file']
        body.append('<figure><a href="'+esc(name)+'"><img src="'+esc(name)+'" alt="'+esc(r['label'])+'"></a><figcaption>'+esc(r['label'])+' — '+fmt(r['cleanCamera']['fps'],2)+' кадра/с</figcaption></figure>')
    body+=['</div></section><section><h2>Восстановление и завершение</h2>',
      '<p>Кампания: '+esc(campaign['outcome'])+'; штатная остановка подтверждена: '+esc(campaign['cleanupConfirmed'])+
      '; полное время, включая запуск/перезапуск/остановку: '+fmt(campaign['elapsedSeconds']/60,2)+' мин.</p>',
      '<p>Render-CVars восстановлены с обратным чтением: '+esc(all(r['restored'] for r in render.values()))+
      '. Во всех трёх пробах собственные камеры удалены и настройки мира не менялись: '+esc(all(c['ownSensorsRemoved'] and c['worldSettingsUnchanged'] for c in cameras))+'.</p>',
      '<p>Независимая конечная проверка: runtime-процессов '+str(len(final['processes']))+
      '; Presenter / Driving Control / CARLA порты закрыты: '+esc(not any(final['portsListening'].values()))+
      '; тот же Test сохранён: '+esc(final['testPreserved'])+'. Stale наблюдался примерно раз в секунду; ноль таких чтений не доказывает свежесть каждого сообщения.</p>',
      '<p>PASS означает завершённый диагностический сценарий, не квалификацию Vision Lab. Test, VM-диск, данные, сертификаты, зависимости и кэши сохранены; Factory/CARLA не пересобирались, Docker Engine не перезапускался.</p>',
      '<p>Начальная инструментальная попытка: '+esc(initial['outcome'] if initial else 'Н/д')+
      ', '+fmt(initial['elapsedSeconds']/60 if initial else None,2)+
      ' мин. Ограничение селектора 30 тысяч записей сработало до отключения объектов. Большие группы переведены на журналируемые пакеты по 256, смешанные владельцы защищены; затем выполнен новый сценарий. Это время не скрыто внутри успешного замера.</p>',
      '<p>Для каждого static/motion/restored-профиля сохранены точные SHA-256 исполненных измерительных модулей. Варианты отправки actor/instance-запросов зафиксированы отдельно; стоимость переходов не входит в FPS-фазы. Движение и статическая сцена не трактуются как идентичный replay.</p>',
      '<p><a href="analysis.json">Все измерения и точные границы</a> · <a href="render-scene-static-scene-settings.json">Изменения статической сцены</a> · <a href="render-scene-restored-static-scene-settings.json">Свежий процесс и инвентаризация</a></p></section></main></html>']
    (root/'report.html').write_text('\n'.join(body)+'\n')
    print(json.dumps(dict(report=str(root/'report.html'),phases=len(rows))),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);build(p.parse_args().root)
