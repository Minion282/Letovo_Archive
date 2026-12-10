"""Browser acceptance against an explicitly prepared, fresh local instance."""
import json
import os
import shutil
from urllib.parse import urlparse
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18085').rstrip('/')
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'work' / 'browser'
PASSWORD = 'Browser-Archive-2027!'
if urlparse(BASE).hostname not in ('localhost', '127.0.0.1'):
    raise SystemExit('Браузерный сценарий разрешён только на локальном тестовом экземпляре.')


def setup_token():
    token = os.environ.get('SETUP_TOKEN', '')
    path = os.environ.get('BROWSER_ENV_FILE')
    if path:
        for line in Path(path).read_text(encoding='utf-8').splitlines():
            if line.startswith('SETUP_TOKEN='):
                token = line.split('=', 1)[1]
    if not token:
        raise SystemExit('Задайте BROWSER_ENV_FILE с токеном отдельного тестового экземпляра.')
    return token


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    completed = []
    with sync_playwright() as engine:
        options = {'headless': True, 'args': ['--no-sandbox']}
        executable = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        if executable:
            options['executable_path'] = executable
        browser = engine.chromium.launch(**options)
        contexts = {role: browser.new_context(viewport={'width':1440, 'height':1050}) for role in ['guest', 'curator', 'student', 'moderator']}
        pages = {role: context.new_page() for role, context in contexts.items()}
        errors = []
        for page in pages.values():
            page.set_default_timeout(10000)
            page.on('pageerror', lambda error: errors.append(str(error)))
        guest, curator, student, moderator = (pages[r] for r in ['guest', 'curator', 'student', 'moderator'])

        def go(page, path):
            response = page.goto(BASE + path)
            assert response.status == 200, (path, response.status)

        def fill(page, values):
            for name, value in values.items():
                page.locator('#id_' + name).fill(value)

        def save(page, label):
            page.get_by_role('button', name=label, exact=True).click()
            assert page.locator('.errorlist').count() == 0, page.locator('.errorlist').all_text_contents()
            assert page.locator('.message.error').count() == 0, page.locator('.message.error').all_text_contents()

        go(guest, '/')
        expect(guest.get_by_role('link', name='Создать архив')).to_be_visible()
        guest.screenshot(path=str(OUT / '01-clean.png'), full_page=True)
        assert guest.request.get(BASE + '/catalog/').status == 404
        go(curator, '/accounts/setup/')
        fill(curator, {'full_name':'Анна Демонстрационная', 'email':'browser.curator@example.test', 'password1':PASSWORD, 'password2':PASSWORD, 'setup_token':setup_token()})
        save(curator, 'Создать учётную запись куратора')
        assert '/manage/settings/' in curator.url
        assert guest.request.get(BASE + '/accounts/setup/').status == 404
        go(guest, '/')
        expect(guest.get_by_text('Архив готовится к открытию', exact=True)).to_be_visible()
        fill(curator, {'name':'Архив исследований кафедры социально-гуманитарных наук Летово', 'description':'Школьные исследования о человеке, обществе и культуре. Вымышленные материалы для локальной демонстрации.', 'organization':'Летово', 'about':'Учебная демонстрация независимого архива. Все имена и исследования вымышлены.'})
        curator.locator('#id_registration_open').check()
        save(curator, 'Создать архив и получить код')
        code = curator.locator('.registration-code').inner_text().strip()
        assert len(code) >= 20
        completed.append('A01/A03/A19: clean instance, curator, permanent closure, setup')
        go(curator, '/manage/classification/section/new/')
        fill(curator, {'name':'История и общество', 'description':'Вымышленные учебные исследования истории и повседневной жизни.', 'topics':'История повседневности\nШкольное сообщество'})
        curator.locator('#id_is_active').check()
        save(curator, 'Сохранить')
        expect(curator.get_by_text('История повседневности', exact=True)).to_be_visible()
        expect(curator.get_by_text('Школьное сообщество', exact=True)).to_be_visible()
        for role, page, name in [('moderator',moderator,'Михаил Проверочный'), ('student',student,'Ирина Учебная')]:
            go(page, '/accounts/register/' + role + '/')
            values={'full_name':name, 'email':'browser.' + role + '@example.test','password1':PASSWORD,'password2':PASSWORD,'archive_code':code}
            if role == 'student':
                values['school_class']='10А'
            fill(page,values)
            save(page, 'Зарегистрироваться')
        expect(moderator.get_by_text('На рассмотрении',exact=False).first).to_be_visible()
        go(curator,'/accounts/users/?view=pending')
        curator.get_by_role('link',name='Михаил Проверочный',exact=True).click()
        moderator_id = curator.url.rstrip('/').split('/')[-1]
        curator.locator('#id_decision').select_option('APPROVED')
        save(curator, 'Сохранить решение')
        go(curator,'/accounts/users/?view=unassigned')
        curator.get_by_role('link',name='Ирина Учебная',exact=True).click()
        curator.locator('#id_moderator').select_option(moderator_id)
        save(curator, 'Сохранить назначение')
        completed.append('A04/A05/A06: separate registration, approval, assignment')
        go(student,'/research/')
        student.get_by_role('link', name='Добавить работу', exact=True).click()
        fill(student,{'title':'Школьная библиотека: пространство встреч','abstract':'Вымышленное исследование использования школьной библиотеки. На учебных данных рассматриваются чтение, совместная работа и обмен идеями.','keywords':'Библиотека, общество, library, библиотека','public_author':'Ирина (учебный пример)'})
        current_year = student.locator('#id_research_year').get_attribute('max')
        assert current_year and current_year.isdecimal() and int(current_year) >= 1900
        student.locator('#id_research_year').fill(current_year)
        student.locator('#id_section').select_option(label='История и общество')
        expect(student.locator('#id_topic')).to_be_enabled()
        expect(student.locator('#id_topic').get_by_role('option', name='История повседневности', exact=True)).to_have_count(1)
        student.locator('#id_topic').select_option(label='История повседневности')
        student.locator('#id_public_author_consent').check()
        student.locator('#id_main_file').set_input_files(str(ROOT / 'demo' / 'fictional-research.pptx'))
        save(student, 'Сохранить черновик')
        work_path = student.url.removeprefix(BASE)
        for cycle, document in enumerate(['fictional-research.docx','fictional-research.pdf']):
            go(student,work_path+'submit/')
            student.locator('#id_confirm').check()
            save(student, 'Подтвердить отправку')
            go(moderator,work_path+'decision/')
            moderator.locator('#id_action').select_option('CHANGES_REQUESTED')
            fill(moderator,{'comment':f'Учебная проверка {cycle + 1}: уточните описание источников.'})
            moderator.locator('#id_confirm').check()
            save(moderator, 'Сохранить подтверждённое решение')
            go(student,'/research/notifications/')
            expect(student.get_by_text('Исследование возвращено на доработку.',exact=False).first).to_be_visible()
            go(student,work_path+'edit/')
            student.locator('#id_main_file').set_input_files(str(ROOT / 'demo' / document))
            save(student, 'Сохранить черновик')
        go(student,work_path+'submit/')
        student.locator('#id_confirm').check()
        save(student, 'Подтвердить отправку')
        go(moderator,work_path+'decision/')
        moderator.locator('#id_action').select_option('APPROVED')
        moderator.locator('#id_confirm').check()
        save(moderator, 'Сохранить подтверждённое решение')
        work_id=work_path.rstrip('/').split('/')[-1]
        go(guest,'/research/public/'+work_id+'/')
        expect(guest.get_by_role('heading',name='Школьная библиотека: пространство встреч',level=1)).to_be_visible()
        response=guest.request.get(BASE+'/research/public/'+work_id+'/download/')
        assert response.status == 200 and response.headers['content-type'] == 'application/pdf'
        assert 'attachment' in response.headers['content-disposition']
        assert b'%PDF' == response.body()[:4]
        guest.screenshot(path=str(OUT / '02-publication.png'),full_page=True)
        completed.append('A07/A09/A11/A21: PPTX -> return -> DOCX -> return -> PDF -> approved, guest download')
        go(curator,work_path+'visibility/')
        fill(curator,{'reason':'Учебная проверка снятия публикации.'})
        curator.locator('#id_confirm').check()
        save(curator, 'Сохранить изменение видимости')
        assert guest.request.get(BASE+'/research/public/'+work_id+'/').status == 404
        assert guest.request.get(BASE+'/research/public/'+work_id+'/download/').status == 404
        go(curator,work_path+'visibility/')
        curator.locator('#id_confirm').check()
        save(curator, 'Сохранить изменение видимости')
        assert guest.request.get(BASE+'/research/public/'+work_id+'/').status == 200
        completed.append('A14: immediate withdrawal and restore same publication')
        go(guest,'/catalog/?q=библиотека')
        expect(guest.get_by_role('link',name='Школьная библиотека: пространство встреч')).to_be_visible()
        guest.screenshot(path=str(OUT/'03-catalog-desktop.png'),full_page=True)
        guest.set_viewport_size({'width':390,'height':844})
        guest.reload()
        assert guest.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        guest.screenshot(path=str(OUT/'04-catalog-mobile.png'),full_page=True)
        completed.append('A15: Cyrillic search, desktop/mobile without horizontal overflow')
        assert not errors, errors
        browser.close()
    (OUT/'result.json').write_text(json.dumps({'passed':completed,'browser_errors':errors},ensure_ascii=False,indent=2),encoding='utf-8')
    for item in completed:
        print('PASS',item)


if __name__ == '__main__':
    run()
