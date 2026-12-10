"""V1.1 browser acceptance on an untouched, isolated fictional demo instance."""
import json
import os
import shutil
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18084').rstrip('/')
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'work' / 'browser-v11'
PASSWORD = 'Demo-Archive-2027!'
if urlparse(BASE).hostname not in ('127.0.0.1', 'localhost'):
    raise SystemExit('Используйте отдельное локальное демонстрационное окружение.')


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    passed, errors = [], []
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        executable = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        if executable: options['executable_path'] = executable
        browser = p.chromium.launch(**options)
        contexts = {role: browser.new_context(viewport={'width':1440,'height':1050}) for role in ['curator','student','moderator','guest']}
        pages = {role:ctx.new_page() for role,ctx in contexts.items()}
        for page in pages.values():
            page.set_default_timeout(15000)
            page.on('pageerror', lambda error: errors.append(str(error)))
        curator, student, moderator, guest = [pages[r] for r in ['curator','student','moderator','guest']]

        def go(page, path):
            response=page.goto(BASE+path)
            assert response.status==200,(path,response.status)

        def fill(page, values):
            for key,value in values.items():page.locator('#id_'+key).fill(value)

        def save(page, label):
            page.get_by_role('button',name=label,exact=True).click()
            assert page.locator('.errorlist').count()==0,page.locator('.errorlist').all_text_contents()

        def screenshot(page,name):
            page.evaluate('document.activeElement && document.activeElement.blur(); window.scrollTo(0,0)')
            page.evaluate('document.fonts.ready')
            page.screenshot(path=str(OUT/name),full_page=True,animations='disabled')
            assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth'),name

        def mark(text):
            passed.append(text)
            print('PASS',text,flush=True)

        for role,page in [('curator',curator),('student',student),('moderator',moderator)]:
            go(page,'/accounts/login/')
            fill(page,{'username':role+'@example.test','password':PASSWORD})
            page.locator('main button[type=submit]').click()
            assert '/research/' in page.url
        go(curator,'/research/')
        screenshot(curator,'01-curator-desktop.png')
        go(curator,'/manage/classification/section/new/')
        fill(curator,{'name':'Библиотеки и город','description':'Исследования городских библиотек, чтения и общественных пространств.','topics':'Библиотечные сообщества\nГородские пространства\nЧтение и общество'})
        curator.locator('#id_is_active').check()
        curator.locator('main button[type=submit]').click()
        assert curator.locator('.errorlist').count()==0
        group=curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading',name='Библиотеки и город',exact=True))
        expect(group.locator('.topic-row')).to_have_count(3)
        section_path=group.get_by_role('link',name='Изменить раздел',exact=True).get_attribute('href')
        section_id=section_path.rstrip('/').split('/')[-1]
        group.get_by_role('link',name='Добавить несколько тем',exact=True).click()
        fill(curator,{'names':'История библиотек\nЦифровая культура'})
        curator.locator('main button[type=submit]').click()
        expect(curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading',name='Библиотеки и город',exact=True)).locator('.topic-row')).to_have_count(5)
        go(curator,'/manage/classification/section/new/')
        fill(curator,{'name':'Исторические источники','description':'Методы работы с вымышленными источниками.','topics':'Устная история\nАрхивные документы'})
        curator.locator('#id_is_active').check()
        curator.locator('main button[type=submit]').click()
        second_group=curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading',name='Исторические источники',exact=True))
        second_id=second_group.get_by_role('link',name='Изменить раздел',exact=True).get_attribute('href').rstrip('/').split('/')[-1]
        curator.get_by_role('button',name='Переместить раздел Исторические источники вверх',exact=True).click()
        assert curator.locator('.taxonomy-section h2').all_text_contents()[-2:]==['Исторические источники','Библиотеки и город']
        topic_group=curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading',name='Библиотеки и город',exact=True))
        if topic_group.locator('details.section-topics').get_attribute('open') is None:
            topic_group.locator('summary').click()
        curator.get_by_role('button',name='Переместить тему Городские пространства вверх',exact=True).click()
        go(curator,section_path)
        fill(curator,{'description':'Описание изменено: библиотеки, чтение и городские сообщества.'})
        curator.locator('main button[type=submit]').click()
        expect(curator.get_by_text('Описание изменено: библиотеки, чтение и городские сообщества.',exact=True)).to_be_visible()
        screenshot(curator,'02-classification-desktop.png')
        curator.set_viewport_size({'width':390,'height':844})
        screenshot(curator,'03-classification-mobile.png')
        curator.evaluate('window.scrollTo(0,document.body.scrollHeight)')
        expect(curator.get_by_role('link',name='Вернуться в личный кабинет',exact=True)).to_be_in_viewport()
        curator.get_by_role('link',name='Вернуться в личный кабинет',exact=True).click()
        expect(curator.get_by_role('heading',name='Управление архивом',exact=True)).to_be_visible()
        curator.set_viewport_size({'width':1440,'height':1050})
        mark('Section descriptions, bulk topics at creation and later, explicit ordering, persistent dashboard return')

        go(student,'/accounts/profile/')
        fill(student,{'full_name':'Алексей Исследователь','school_class':'11А'})
        student.locator('main button[type=submit]').click()
        assert student.locator('.errorlist').count()==0
        go(student,'/research/new/')
        expect(student.locator('#id_topic option')).to_have_count(1)
        student.locator('#id_section').select_option(section_id)
        expect(student.locator('#id_topic option')).to_have_count(6)
        student.locator('#id_topic').select_option(label='Городские пространства')
        student.locator('#id_section').select_option(second_id)
        expect(student.locator('#id_topic option')).to_have_count(3)
        assert student.locator('#id_topic option').all_text_contents()==['Без темы','Устная история','Архивные документы']
        student.locator('#id_topic').select_option(label='Устная история')
        fill(student,{'title':'Городская библиотека как место общения','abstract':'Вымышленное исследование городских библиотек на учебных материалах.','keywords':'библиотека, город, история','research_year':'2019'})
        student.locator('#id_use_account_name').check()
        expect(student.locator('#id_public_author')).to_have_value('Алексей Исследователь')
        assert student.locator('#id_public_author').evaluate('(e)=>e.readOnly')
        student.locator('#id_main_file').set_input_files(str(ROOT/'demo/fictional-research.pptx'))
        screenshot(student,'04-editor-desktop.png')
        student.set_viewport_size({'width':390,'height':844})
        screenshot(student,'05-editor-mobile.png')
        student.set_viewport_size({'width':1440,'height':1050})
        save(student,'Сохранить черновик')
        work_path=student.url.removeprefix(BASE)
        go(student,work_path+'submit/')
        student.locator('#id_confirm').check()
        save(student,'Подтвердить отправку')
        go(moderator,'/research/')
        expect(moderator.get_by_role('link',name='Городская библиотека как место общения',exact=True)).to_be_visible()
        assert moderator.locator('select[name=status],select[name=decision]').count()==0
        assert moderator.get_by_role('link',name='Черновики',exact=True).count()==0
        screenshot(moderator,'06-moderator-desktop.png')
        mark('Dependent topics, current account author, historical research year, one moderator filter without drafts')

        go(moderator,work_path+'decision/')
        version_id=moderator.locator('#id_version_pk').input_value()
        go(student,work_path+'recall/')
        student.locator('#id_confirm').check()
        student.locator('main button[type=submit]').click()
        assert moderator.request.get(BASE+work_path).status==404
        assert moderator.request.get(BASE+work_path+'versions/'+version_id+'/download/').status==404
        go(moderator,'/research/?view=all')
        assert moderator.get_by_role('link',name='Городская библиотека как место общения',exact=True).count()==0
        go(student,work_path+'edit/')
        fill(student,{'title':'Городская библиотека: доработанное исследование','abstract':'Уточнённое описание с вымышленными источниками.'})
        student.locator('#id_main_file').set_input_files(str(ROOT/'demo/fictional-research.docx'))
        save(student,'Сохранить черновик')
        go(student,work_path+'submit/')
        student.locator('#id_confirm').check()
        save(student,'Подтвердить отправку')
        go(moderator,work_path+'decision/')
        assert moderator.locator('#id_version_pk').input_value()!=version_id
        moderator.locator('#id_action').select_option('APPROVED')
        moderator.locator('#id_confirm').check()
        moderator.locator('main button[type=submit]').click()
        work_id=work_path.rstrip('/').split('/')[-1]
        go(guest,'/research/public/'+work_id+'/')
        expect(guest.get_by_text('2019',exact=True)).to_be_visible()
        expect(guest.get_by_text('Алексей Исследователь',exact=True)).to_be_visible()
        download=guest.request.get(BASE+'/research/public/'+work_id+'/download/')
        assert download.status==200 and 'wordprocessingml' in download.headers['content-type']
        go(guest,'/catalog/?year=2019')
        expect(guest.get_by_role('link',name='Городская библиотека: доработанное исследование',exact=True)).to_be_visible()
        screenshot(guest,'07-catalog-desktop.png')
        guest.set_viewport_size({'width':390,'height':844})
        screenshot(guest,'08-catalog-mobile.png')
        mark('Student recall revokes moderator files, resubmission creates new version, approval exposes exact DOCX and year2019')

        go(student,'/accounts/profile/')
        fill(student,{'full_name':'Алексей Новое Имя','email':'student.updated@example.test','current_password':PASSWORD})
        student.locator('main button[type=submit]').click()
        assert student.locator('.errorlist').count()==0
        screenshot(student,'09-profile-desktop.png')
        go(guest,'/research/public/'+work_id+'/')
        expect(guest.get_by_text('Алексей Исследователь',exact=True)).to_be_visible()
        assert guest.get_by_text('Алексей Новое Имя',exact=True).count()==0
        login_check=browser.new_page()
        go(login_check,'/accounts/login/')
        fill(login_check,{'username':'student.updated@example.test','password':PASSWORD})
        login_check.locator('main button[type=submit]').click()
        assert '/research/' in login_check.url
        mark('Profile name/class/email editing, same password login, immutable public author snapshot')

        nojs=browser.new_context(java_script_enabled=False,viewport={'width':390,'height':844}).new_page()
        go(nojs,'/accounts/login/')
        fill(nojs,{'username':'student.updated@example.test','password':PASSWORD})
        nojs.locator('main button[type=submit]').click()
        go(nojs,'/research/new/')
        fill(nojs,{'title':'Черновик без JavaScript','abstract':'Введённый текст сохраняется при обновлении списка тем.'})
        nojs.locator('#id_section').select_option(second_id)
        nojs.get_by_role('button',name='Обновить темы',exact=True).click()
        expect(nojs.locator('#id_title')).to_have_value('Черновик без JavaScript')
        expect(nojs.locator('#id_topic option')).to_have_count(3)
        mark('Core editor preserves metadata and shows selected-section topics without JavaScript')
        assert not errors,errors
        browser.close()
    (OUT/'result.json').write_text(json.dumps({'passed':passed,'browser_errors':errors},ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':run()
