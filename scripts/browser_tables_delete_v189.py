"""Pixel-sized tables and permanent deletion on an isolated local demo."""
import json,os,re,shutil
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[1]
BASE=os.environ.get('BROWSER_BASE_URL','http://127.0.0.1:18161').rstrip('/')
if urlsplit(BASE).hostname not in ('localhost','127.0.0.1') or os.environ.get('IVR_QA_ALLOW_FIXTURES')!='1':
    raise SystemExit('Use an isolated local demo; set IVR_QA_ALLOW_FIXTURES=1.')
OUT=ROOT/'work/tables-delete-v189';OUT.mkdir(parents=True,exist_ok=True)
report={'checks':[],'javascript_errors':[],'measurements':[]}
def record(message):report['checks'].append(message);print('PASS',message,flush=True)
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium'),headless=True,args=['--no-sandbox'])
    pages={r:browser.new_page(viewport={'width':1440,'height':1000}) for r in ('student','moderator','curator','guest')}
    for page in pages.values():
        page.set_default_timeout(20000);page.on('pageerror',lambda e:report['javascript_errors'].append(str(e)))
        page.on('dialog',lambda d:d.accept())
    student,moderator,curator,guest=pages.values();policy=None
    def go(page,path):
        response=page.goto(BASE+path);assert response.status==200,(path,response.status)
    def save(page,label):
        page.get_by_role('button',name=label,exact=True).click();expect(page.locator('.errorlist')).to_have_count(0)
    def ready(page):page.wait_for_function('!!document.querySelector("[data-document-widget]")?.documentEditor')
    def login(page,role):
        go(page,'/accounts/login/');page.locator('#id_username').fill(role+'@example.test');page.locator('#id_password').fill('Demo-Archive-2027!');save(page,'Войти')
        if role!='curator':
            go(page,'/accounts/divisions/');select=page.locator('#id_division')
            if select.count():
                opts=select.locator('option').evaluate_all('(ns)=>ns.filter(n=>n.value).map(n=>({id:n.value,name:n.textContent}))');select.select_option(next(v['id'] for v in opts if 'гуманитар' in v['name'].lower()));save(page,'Открыть раздел')
    def new(title):
        go(student,'/research/new/');ready(student)
        for field,value in {'title':title,'abstract':'Проверка точной ширины таблицы и удаления работы.','keywords':'проверка, таблица'}.items():student.locator('#id_'+field).fill(value)
        opts=student.locator('#id_section option').evaluate_all('(ns)=>ns.filter(n=>n.value).map(n=>n.value)');student.locator('#id_section').select_option(opts[0])
        prose=student.locator('.document-prose');prose.click();prose.press_sequentially('Исследование с таблицей.');prose.press('Enter')
    def saved():
        save(student,'Сохранить черновик');student.wait_for_url(re.compile(r'/research/[0-9a-f-]{36}/$'));return student.url.removeprefix(BASE)
    def width(page,selector,expected,label):
        table=page.locator(selector).first
        data=table.evaluate('n=>({width:n.getBoundingClientRect().width,columns:Array.from(n.querySelectorAll("col")).map(c=>c.style.width),wrapper:n.parentElement.className})')
        assert abs(data['width']-expected)<1,(label,data,expected)
        assert data['wrapper']=='tableWrapper',data
        report['measurements'].append({'stage':label,**data})
    try:
        for role in ('student','moderator','curator'):login(pages[role],role)
        go(curator,'/manage/settings/organization/');policy=curator.locator('#id_allow_card_images').is_checked();curator.locator('#id_allow_card_images').uncheck();save(curator,'Сохранить архив')
        new('Таблица и удаление '+datetime.now(timezone.utc).isoformat())
        student.locator('[data-document-command="table"]').click()
        student.locator('[data-table-columns]').fill('2');student.locator('[data-table-rows]').fill('2')
        cols=student.locator('[data-table-column]');cols.nth(0).fill('100');cols.nth(1).fill('180')
        width(student,'.document-prose table',280,'editor 100+180')
        for align in ('left','center','right'):
            student.locator('[data-table-alignment]').select_option(align)
            data=student.locator('.document-prose table').evaluate('n=>{const a=n.getBoundingClientRect(),b=n.parentElement.getBoundingClientRect();return {left:a.left,right:a.right,containerLeft:b.left,containerRight:b.right}}')
            delta=abs(data['left']-data['containerLeft']) if align=='left' else abs(data['right']-data['containerRight']) if align=='right' else abs((data['left']+data['right'])/2-(data['containerLeft']+data['containerRight'])/2)
            assert delta<1,(align,data)
        record('Column widths are pixels; 100+180 makes a 280px table with visible left/center/right alignment')
        cols.nth(0).fill('1000');width(student,'.document-prose table',1180,'wide editor')
        student.set_viewport_size({'width':390,'height':900})
        assert student.locator('.document-prose .tableWrapper').evaluate('n=>n.scrollWidth>n.clientWidth')
        assert student.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        record('A wide table retains column sizes and scrolls inside the document on mobile')
        student.set_viewport_size({'width':1440,'height':1000});cols.nth(0).fill('100')
        student.locator('[data-assets-files]').set_input_files(str(ROOT/'demo/fictional-research.pdf'));expect(student.locator('[data-assets-list] li')).to_have_count(1)
        attachment=student.locator('[data-assets-list] a').get_attribute('href')
        path=saved();width(student,'[data-document-readonly-content] table',280,'private draft')
        go(student,path+'edit/');ready(student);width(student,'.document-prose table',280,'reload')
        path=saved();go(student,path+'submit/');width(student,'[data-document-readonly-content] table',280,'submission')
        student.locator('#id_confirm').check();save(student,'Подтвердить отправку')
        go(moderator,path+'decision/');ready(moderator);width(moderator,'.document-prose table',280,'moderator')
        assert moderator.request.get(BASE+path+'delete/').status==404
        moderator.locator('#id_action').select_option('APPROVED');moderator.locator('#id_confirm').check();save(moderator,'Подтвердить решение')
        public='/research/public/'+path.strip('/').split('/')[-1]+'/'
        go(guest,public);width(guest,'[data-document-readonly-content] table',280,'public')
        assert guest.request.get(BASE+attachment).status==200
        record('Exact table width persists through draft, reload, submission, review and publication')
        assert student.request.get(BASE+path+'delete/').status==404
        student.set_viewport_size({'width':390,'height':900})
        go(student,public);student.get_by_role('link',name='Снять с публикации',exact=True).click()
        student.locator('#id_reason').fill('Прошу снять работу с публикации.');save(student,'Отправить запрос')
        expect(student.get_by_text('Запрос на снятие ожидает решения',exact=True)).to_be_visible()
        assert guest.request.get(BASE+public).status==200
        curator.set_viewport_size({'width':390,'height':900})
        go(curator,'/research/');curator.get_by_role('link',name=re.compile('Запросы на снятие с публикации')).click()
        expect(curator.get_by_role('link',name='student@example.test',exact=True)).to_have_attribute('href',re.compile('^mailto:student'))
        assert curator.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        save(curator,'Отказать');assert guest.request.get(BASE+public).status==200
        go(student,path);student.get_by_role('link',name='Снять с публикации',exact=True).click();save(student,'Отправить запрос')
        go(curator,'/research/withdrawal-requests/');save(curator,'Одобрить снятие')
        assert guest.request.get(BASE+public).status==404
        assert guest.request.get(BASE+attachment).status==404
        go(student,path);expect(student.get_by_text('Снято с публикации',exact=True).first).to_be_visible()
        record('The student requests withdrawal; only the curator sees their email and can deny or approve; approval closes public file URLs')
        go(student,path+'delete/');student.get_by_role('link',name='Отмена',exact=True).click()
        go(student,path+'delete/');student.locator('#id_confirm').check();save(student,'Удалить навсегда');student.wait_for_url(re.compile(r'/research/(?:\?.*)?$'))
        for route in (path,public,attachment,path+'edit/',path+'delete/'):
            assert student.request.get(BASE+route).status==404,route
        record('Student cancels deletion safely, then permanently deletes the withdrawn work')
        new('Черновик для удаления куратором '+datetime.now(timezone.utc).isoformat());path=saved()
        go(curator,path);expect(curator.get_by_role('link',name='Удалить работу',exact=True)).to_be_visible()
        go(curator,path+'delete/');curator.locator('#id_confirm').check();save(curator,'Удалить навсегда')
        assert student.request.get(BASE+path).status==404
        record('Curator permanently deletes another author’s draft')
        assert not report['javascript_errors'],report['javascript_errors'];report['status']='passed'
    except Exception as e:
        report['status']='failed';report['error']=str(e);raise
    finally:
        if policy is not None:
            go(curator,'/manage/settings/organization/');curator.locator('#id_allow_card_images').set_checked(policy);save(curator,'Сохранить архив')
        (OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));browser.close()
print(json.dumps({'checks':len(report['checks']),'measurements':len(report['measurements']),'javascript_errors':report['javascript_errors']}))
