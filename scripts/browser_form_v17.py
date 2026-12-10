"""Local fictional browser proof for research/material file fields in V1.7."""
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18127').rstrip('/')
if urlparse(BASE).hostname not in ('localhost', '127.0.0.1'):
    raise SystemExit('Use only the isolated local fictional QA database.')
OUT = ROOT / 'work' / 'form-v17'


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    title = 'Исследование без приложения V1.7 ' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    report = {'status': 'running', 'passed': [], 'javascript_errors': [], 'proof': {}}

    def record(message, **values):
        report['passed'].append(message)
        report['proof'].update(values)
        (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print('PASS', message, flush=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which('chromium'), headless=True, args=['--no-sandbox'])
        page = browser.new_page(viewport={'width': 1440, 'height': 1100})
        page.set_default_timeout(20000)
        page.on('pageerror', lambda error: report['javascript_errors'].append(str(error)))

        def go(path):
            response = page.goto(BASE + path)
            assert response and response.status == 200, (path, response.status if response else None)

        def no_overflow():
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), 'Horizontal page overflow'

        go('/accounts/login/')
        page.locator('#id_username').fill('student@example.test')
        page.locator('#id_password').fill('Demo-Archive-2027!')
        page.locator('main button[type=submit]').click()
        go('/accounts/divisions/')
        division = page.locator('#id_division')
        options = division.locator('option').evaluate_all('(es)=>es.filter(e=>e.value).map(e=>({id:e.value,text:e.textContent}))')
        chosen = next(value for value in options if 'гуманитар' in value['text'].lower())
        division.select_option(chosen['id'])
        page.get_by_role('button', name='Открыть раздел', exact=True).click()
        go('/research/new/')
        page.wait_for_function('!!document.querySelector("[data-document-widget]")?.documentEditor?.editor')
        expect(page.locator('#id_kind')).to_have_value('RESEARCH')
        expect(page.locator('#id_main_file')).to_be_hidden()
        expect(page.locator('#id_main_file')).to_be_disabled()
        expect(page.get_by_role('heading', name='Дополнительные материалы', exact=True)).to_be_visible()
        expect(page.locator('[data-research-body]')).to_be_visible()
        no_overflow()
        record('Research opens with the text editor and supplemental materials; separate primary-file field is hidden and disabled')

        page.locator('#id_kind').select_option('MATERIAL')
        expect(page.locator('#id_main_file')).to_be_visible()
        expect(page.locator('#id_main_file')).to_be_enabled()
        expect(page.locator('[data-research-body]')).to_be_hidden()
        page.screenshot(path=str(OUT / 'material-desktop.png'), full_page=True)
        no_overflow()
        page.locator('#id_kind').select_option('RESEARCH')
        expect(page.locator('#id_main_file')).to_be_hidden()
        expect(page.locator('#id_main_file')).to_be_disabled()
        expect(page.locator('[data-research-body]')).to_be_visible()
        record('Switching types immediately toggles the primary-file field and editor, then restores the research form')

        page.locator('#id_title').fill(title)
        page.locator('#id_abstract').fill('Текстовое исследование с дополнительным файлом без отдельного приложения к работе.')
        page.locator('#id_keywords').fill('исследование, проверка')
        categories = page.locator('#id_section option').evaluate_all('(es)=>es.filter(e=>e.value).map(e=>e.value)')
        with page.expect_response(lambda response: '/research/topics/' in response.url) as topics_response:
            page.locator('#id_section').select_option(categories[0])
        assert topics_response.value.status == 200
        expect(page.locator('[data-topic-help]')).not_to_contain_text('Не удалось')
        page.evaluate('document.querySelector("[data-document-widget]").documentEditor.editor.commands.setContent({type:"doc",content:[{type:"paragraph",content:[{type:"text",text:"Основной текст исследования без отдельного приложения. Дополнительный материал прилагается отдельно."}]}]})')
        page.locator('[data-assets-files]').set_input_files(str(ROOT / 'demo' / 'fictional-research.pdf'))
        expect(page.locator('[data-assets-list] [data-asset-id]')).to_have_count(1)
        expect(page.locator('[data-assets-add]')).to_have_text('Добавить ещё')
        attachment = json.loads(page.locator('#id_attachments').input_value())[0]
        page.screenshot(path=str(OUT / 'research-desktop.png'), full_page=True)
        page.set_viewport_size({'width': 390, 'height': 844})
        no_overflow()
        expect(page.locator('#id_main_file')).to_be_hidden()
        page.screenshot(path=str(OUT / 'research-mobile.png'), full_page=True)
        page.get_by_role('button', name='Сохранить черновик', exact=True).click()
        page.wait_for_url(re.compile(r'/research/[0-9a-f-]+/$'))
        assert page.locator('.errorlist').count() == 0, page.locator('.errorlist').all_text_contents()
        path = urlparse(page.url).path
        go(path + 'edit/')
        page.wait_for_function('!!document.querySelector("[data-document-widget]")?.documentEditor?.editor')
        expect(page.locator('#id_kind')).to_have_value('RESEARCH')
        expect(page.locator('#id_main_file')).to_be_hidden()
        expect(page.locator('[data-assets-list] [data-asset-id]')).to_have_count(1)
        assert json.loads(page.locator('#id_attachments').input_value()) == [attachment]
        assert 'Основной текст исследования' in page.locator('.tiptap').inner_text()
        no_overflow()
        record('Research saves and reopens with text and supplemental PDF, without primary file; desktop and mobile have no page overflow', work_path=path, attachment=attachment)
        assert report['javascript_errors'] == [], report['javascript_errors']
        browser.close()
    report['status'] = 'passed'
    (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print('PASS all form checks, no JavaScript errors', flush=True)


if __name__ == '__main__':
    run()
