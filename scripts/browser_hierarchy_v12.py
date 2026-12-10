"""Repeatable browser acceptance for a seeded, local V1.2 organization.

Creates and logically deletes only its own fictional third division and children.
Run against an isolated demo with two pre-existing divisions. Secrets are never
captured on the one-time registration-code page.
"""
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18088').rstrip('/')
OUT = ROOT / 'docs' / 'screenshots-v1.2'
REPORT = ROOT / 'work' / 'browser-hierarchy-v12.json'
PASSWORD = 'Demo-Archive-2027!'
if urlparse(BASE).hostname not in ('127.0.0.1', 'localhost'):
    raise SystemExit('Этот изменяющий сценарий разрешён только на отдельном локальном демо.')


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    completed, errors = [], []
    suffix = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    division_name = f'Проверочный раздел {suffix}'
    category_name = f'Городская культура {suffix}'
    created_division = None
    with sync_playwright() as engine:
        options = {'headless': True, 'args': ['--no-sandbox']}
        executable = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        if executable:
            options['executable_path'] = executable
        browser = engine.chromium.launch(**options)
        contexts = {role: browser.new_context(viewport={'width': 1440, 'height': 1050}) for role in ['guest', 'curator', 'student']}
        pages = {role: context.new_page() for role, context in contexts.items()}
        for page in pages.values():
            page.set_default_timeout(15000)
            page.on('pageerror', lambda error: errors.append(str(error)))
        guest, curator, student = (pages[role] for role in ['guest', 'curator', 'student'])

        def go(page, path):
            response = page.goto(BASE + path)
            assert response and response.status == 200, (path, response.status if response else None)

        def fill(page, data):
            for name, value in data.items():
                page.locator('#id_' + name).fill(value)

        def save(page, name='Сохранить'):
            page.get_by_role('button', name=name, exact=True).click()
            assert page.locator('.errorlist').count() == 0, page.locator('.errorlist').all_text_contents()
            assert page.locator('.message.error').count() == 0, page.locator('.message.error').all_text_contents()

        def snapshot(page, name):
            page.evaluate('document.activeElement && document.activeElement.blur(); window.scrollTo(0,0)')
            page.evaluate('document.fonts.ready')
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), name
            page.screenshot(path=str(OUT / name), full_page=True, animations='disabled')

        def mark(text):
            completed.append(text)
            print('PASS', text, flush=True)

        def confirm_delete(page):
            expect(page.get_by_role('heading', name='Удалить', exact=False)).to_be_visible()
            page.locator('#id_confirm').check()
            save(page, 'Удалить и скрыть публикации')

        try:
            go(guest, '/')
            expect(guest.locator('.division-navigation a')).to_have_count(2)
            expect(guest.locator('.section-card')).to_have_count(2)
            expect(guest.get_by_role('heading', level=1)).to_have_text('Летово')
            seed_links = guest.locator('.division-navigation a').evaluate_all('(links) => links.map(link => ({name:link.textContent.trim(), path:link.getAttribute("href")}))')
            snapshot(guest, 'archive-01-organization-desktop.png')
            guest.locator('.section-card').first.click()
            expect(guest.get_by_role('heading', level=1)).to_have_text(seed_links[0]['name'])
            assert guest.locator('main .classification-list .prose').count() >= 1
            expect(guest.locator('main .classification-list .prose').first).not_to_have_text('')
            snapshot(guest, 'archive-02-division-desktop.png')
            mark('Organization home and two division navigation/cards; public division categories and descriptions')

            for role, page in [('curator', curator), ('student', student)]:
                go(page, '/accounts/login/')
                fill(page, {'username': role + '@example.test', 'password': PASSWORD})
                page.locator('main button[type=submit]').click()
                assert '/accounts/login/' not in page.url
            go(curator, '/manage/settings/')
            expect(curator.get_by_role('heading', name='Что вы хотите настроить?', exact=True)).to_be_visible()
            expect(curator.locator('main').get_by_role('link', name='Организация', exact=False)).to_be_visible()
            snapshot(curator, 'archive-03-settings-choice-desktop.png')
            curator.locator('main').get_by_role('link', name='Раздел архива', exact=False).click()
            curator.get_by_role('link', name='Добавить раздел архива', exact=True).click()
            fill(curator, {'name': division_name})
            curator.get_by_role('button', name='Сохранить', exact=True).click()
            assert curator.locator('#id_description').evaluate('(input) => input.validity.valueMissing')
            # Also reach the server's own validation through the same HTML form.
            curator.locator('main form').evaluate('(form) => { form.noValidate = true; }')
            curator.get_by_role('button', name='Сохранить', exact=True).click()
            expect(curator.locator('.errorlist')).to_be_visible()
            expect(curator.locator('#id_name')).to_have_value(division_name)
            fill(curator, {'description': 'Вымышленный раздел для браузерной приёмки. Категории и темы создаются только в нём.'})
            curator.locator('#id_is_active').check()
            curator.locator('#id_registration_open').check()
            save(curator)
            expect(curator.locator('.registration-code')).to_be_visible()
            classification_link = curator.get_by_role('link', name='Добавить категории и темы', exact=True)
            created_division = parse_qs(urlparse(classification_link.get_attribute('href')).query)['division'][0]
            classification_link.click()
            curator.get_by_role('link', name='Добавить категорию с темами', exact=True).click()
            expect(curator.locator('#id_division')).to_have_value(created_division)
            fill(curator, {'name': category_name, 'description': 'Вымышленное описание категории для проверки структуры.', 'topics': 'Повседневная жизнь | Учебное описание повседневной жизни\nУстная история | Учебное описание устной истории'})
            curator.locator('#id_is_active').check()
            save(curator)
            group = curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading', name=category_name, exact=True))
            expect(group.locator('.topic-row')).to_have_count(2)
            expect(group.locator('details.section-topics')).to_have_attribute('open', '')
            group.get_by_role('link', name='Добавить несколько тем', exact=True).click()
            fill(curator, {'names': 'Архивные источники | Учебное описание архивных источников'})
            save(curator, 'Добавить темы')
            group = curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading', name=category_name, exact=True))
            expect(group.locator('.topic-row')).to_have_count(3)
            snapshot(curator, 'archive-04-category-topics-desktop.png')
            mark('Required division description validated by browser and server; fictional third division with described category and inline/bulk topics')

            go(guest, '/divisions/' + created_division + '/')
            expect(guest.get_by_role('heading', level=1)).to_have_text(division_name)
            expect(guest.get_by_text('Учебное описание устной истории', exact=True)).to_be_visible()
            go(student, '/divisions/' + created_division + '/')
            expect(student.get_by_role('heading', level=1)).to_have_text(division_name)
            mark('Guest and independently signed-in student can read the new division descriptions')

            group.locator('.topic-row').first.get_by_role('link', name='Удалить тему', exact=True).click()
            expect(curator.get_by_text('Удаление необратимо через интерфейс.', exact=False)).to_be_visible()
            confirm_delete(curator)
            group = curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading', name=category_name, exact=True))
            expect(group.locator('.topic-row')).to_have_count(2)
            group.get_by_role('link', name='Удалить категорию', exact=True).click()
            confirm_delete(curator)
            expect(curator.get_by_role('heading', name=category_name, exact=True)).to_have_count(0)
            go(curator, '/manage/settings/divisions/')
            own = curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading', name=division_name, exact=True))
            own.get_by_role('link', name='Удалить раздел архива', exact=True).click()
            snapshot(curator, 'archive-05-delete-confirmation-desktop.png')
            confirm_delete(curator)
            expect(curator.get_by_role('heading', name=division_name, exact=True)).to_have_count(0)
            assert guest.request.get(BASE + '/divisions/' + created_division + '/').status == 404
            created_division = None
            mark('Explicit confirmation deletes only the fictional topic, category and division; removed public division URL returns 404')

            guest.set_viewport_size({'width': 390, 'height': 844})
            go(guest, '/')
            expect(guest.locator('.section-card')).to_have_count(2)
            snapshot(guest, 'archive-06-organization-mobile.png')
            go(guest, seed_links[0]['path'])
            snapshot(guest, 'archive-07-division-mobile.png')
            curator.set_viewport_size({'width': 390, 'height': 844})
            go(curator, '/manage/settings/')
            snapshot(curator, 'archive-08-settings-choice-mobile.png')
            mark('390px organization, division and settings pages have no horizontal overflow; both original divisions retained')
            assert not errors, errors
        finally:
            # Clean up only a division created by this run if an assertion fails.
            if created_division:
                try:
                    go(curator, '/manage/settings/divisions/' + created_division + '/delete/')
                    confirm_delete(curator)
                except Exception as cleanup_error:
                    print('CLEANUP BLOCKED', type(cleanup_error).__name__, flush=True)
            REPORT.write_text(json.dumps({'base': BASE, 'passed': completed, 'browser_errors': errors, 'screenshots': sorted(path.name for path in OUT.glob('archive-*.png'))}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            browser.close()
    print(json.dumps({'passed': len(completed), 'browser_errors': errors, 'report': str(REPORT)}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    run()
