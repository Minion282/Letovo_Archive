"""Stress the V1.3 header in isolated local demo, preserving seed divisions.

Temporarily changes the organization title and adds three fictional divisions.
A finally block restores the organization title and logically deletes only the
three divisions created by this run. No seed names or memberships are changed.
"""
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18093').rstrip('/')
OUT = ROOT / 'docs' / 'screenshots-v1.3'
REPORT = ROOT / 'work' / 'browser-header-v13.json'
PASSWORD = 'Demo-Archive-2027!'
if urlparse(BASE).hostname not in ('127.0.0.1', 'localhost'):
    raise SystemExit('Этот сценарий разрешён только на отдельном локальном демо.')


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    passed, errors, owned = [], [], []
    original = None
    long_org = 'Образовательная организация исследовательского обучения, междисциплинарных проектов и общественных инициатив «Вымышленная школа открытых знаний»'
    suffix = datetime.now(timezone.utc).strftime('%H%M%S')
    names = [
        'Междисциплинарные исследования культуры, общественных институтов и исторической памяти ' + suffix,
        'Экологические исследования природных систем, городской среды и устойчивого развития ' + suffix,
        'Математические модели социальных процессов, коммуникаций и образовательной среды ' + suffix,
    ]
    with sync_playwright() as engine:
        options = {'headless': True, 'args': ['--no-sandbox']}
        executable = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        if executable:
            options['executable_path'] = executable
        browser = engine.chromium.launch(**options)
        contexts = {role: browser.new_context(viewport={'width':1440, 'height':1050}) for role in ['guest','curator','student','moderator']}
        pages = {role: context.new_page() for role,context in contexts.items()}
        for page in pages.values():
            page.set_default_timeout(15000)
            page.on('pageerror', lambda error: errors.append(str(error)))
        curator = pages['curator']

        def go(page, path):
            response = page.goto(BASE + path)
            assert response and response.status == 200, (path, response.status if response else None)

        def login(role):
            page = pages[role]
            go(page, '/accounts/login/')
            page.locator('#id_username').fill(role+'@example.test')
            page.locator('#id_password').fill(PASSWORD)
            page.locator('main button[type=submit]').click()
            assert '/accounts/login/' not in page.url

        def check_header(page, authenticated):
            header = page.locator('header.site-header')
            assert header.locator(':scope > *').count() == 1
            assert header.locator('.workspace-bar,.workspace-nav,.division-navigation').count() == 0
            assert header.get_by_role('link', name='Каталог', exact=True).count() == 0
            assert header.get_by_role('link', name='Об архиве', exact=True).count() == 0
            assert header.get_by_text('Присоединиться', exact=False).count() == 0
            assert header.get_by_text('Личный кабинет', exact=True).count() == 0
            expect(header.locator('.brand-name')).to_have_text(long_org)
            expect(header.locator('.desktop-nav .header-division-link')).to_have_count(5)
            expect(header.locator('.mobile-menu .header-division-link')).to_have_count(5)
            assert header.locator('.brand-organization').count() == 0
            if authenticated:
                expect(header.locator('.desktop-nav .account-link')).to_have_text('Мой профиль')
                expect(header.locator('.desktop-nav button')).to_have_text('Выйти')
            else:
                expect(header.locator('.desktop-nav .header-login')).to_have_text('Войти')
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')

        def shot(page, name):
            page.evaluate('document.activeElement && document.activeElement.blur(); window.scrollTo(0,0)')
            page.evaluate('document.fonts.ready')
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), name
            page.screenshot(path=str(OUT/name), full_page=False, animations='disabled')

        try:
            login('curator')
            go(curator, '/manage/settings/organization/')
            original = {name: curator.locator('#id_'+name).input_value() for name in ['name','description','organization','about','theme']}
            curator.locator('#id_organization').fill(long_org)
            curator.get_by_role('button', name='Сохранить организацию', exact=True).click()
            assert curator.locator('.errorlist').count() == 0
            for name in names:
                go(curator, '/manage/settings/divisions/new/')
                curator.locator('#id_name').fill(name)
                curator.locator('#id_description').fill('Вымышленный раздел только для проверки адаптивной шапки. Он будет удалён по завершении сценария.')
                curator.locator('#id_is_active').check()
                curator.locator('#id_registration_open').check()
                curator.get_by_role('button', name='Сохранить', exact=True).click()
                assert curator.locator('.errorlist').count() == 0
                href = curator.get_by_role('link', name='Добавить категории и темы', exact=True).get_attribute('href')
                owned.append(parse_qs(urlparse(href).query)['division'][0])
            go(pages['guest'], '/')
            seed_path = pages['guest'].locator('.desktop-nav .header-division-link').first.get_attribute('href')
            for role in ['student','moderator']:
                login(role)
            for index, role in enumerate(['guest','curator','student','moderator'], 1):
                page = pages[role]
                go(page, seed_path)
                check_header(page, role != 'guest')
                expect(page.locator('.desktop-nav')).to_be_visible()
                assert page.locator('header.site-header').bounding_box()['height'] <= 120
                assert page.locator('main .actions').get_by_role('link', name='Исследования раздела', exact=True).count() == 1
                assert page.locator('main .actions').get_by_role('link').count() == 1
                shot(page, f'header-{index:02d}-{role}-desktop.png')
                passed.append(role + ': five divisions and exact account controls in one top bar')
            page = pages['student']
            for width in [1280,1024,760,390,320]:
                page.set_viewport_size({'width':width,'height':844})
                go(page, seed_path)
                check_header(page, True)
                if width < 1200:
                    expect(page.locator('.desktop-nav')).to_be_hidden()
                    menu = page.locator('details.mobile-menu')
                    menu.locator('summary').click()
                    expect(menu.locator('nav')).to_be_visible()
                    expect(menu.locator('.header-division-link')).to_have_count(5)
                    expect(menu.get_by_role('link',name='Мой профиль',exact=True)).to_be_visible()
                    shot(page, f'header-mobile-menu-{width}.png')
                    menu.locator('summary').click()
                else:
                    expect(page.locator('.desktop-nav')).to_be_visible()
                    shot(page, 'header-1280-desktop.png')
                passed.append(f'{width}px: no horizontal overflow and matching responsive controls')
            assert not errors, errors
        finally:
            if original:
                go(curator, '/manage/settings/organization/')
                for name,value in original.items():
                    field = curator.locator('#id_'+name)
                    field.select_option(value) if name == 'theme' else field.fill(value)
                curator.get_by_role('button', name='Сохранить организацию', exact=True).click()
                assert curator.locator('.errorlist').count() == 0
            for pk in owned:
                go(curator, '/manage/settings/divisions/'+pk+'/delete/')
                curator.locator('#id_confirm').check()
                curator.get_by_role('button', name='Удалить и скрыть публикации', exact=True).click()
                assert curator.locator('.errorlist').count() == 0
            go(curator, '/manage/settings/divisions/')
            expect(curator.locator('main .taxonomy-section')).to_have_count(2)
            go(curator, '/manage/settings/organization/')
            expect(curator.locator('#id_organization')).to_have_value(original['organization'])
            REPORT.write_text(json.dumps({'base':BASE,'checks':passed,'browser_errors':errors,'organization_restored':True,'owned_divisions_deleted':len(owned),'seed_divisions_retained':2},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            browser.close()
    print(json.dumps({'passed':len(passed),'browser_errors':errors,'restored':True},ensure_ascii=False),flush=True)


if __name__ == '__main__':
    run()
