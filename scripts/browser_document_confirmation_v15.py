"""Read-only final checks of the four semantic confirmation forms.

Also refreshes representative cropped documentation images with fixed application
chrome hidden only during capture, so it is not painted over an element crop.
"""
import json
import os
from pathlib import Path
import shutil
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright
from browser_document_ui_v15 import GEOMETRY

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18107').rstrip('/')
if urlparse(BASE).hostname not in ('127.0.0.1', 'localhost'):
    raise SystemExit('Use an isolated local fictional demo instance.')
OUT = ROOT / 'work' / 'document-confirmation-v15'
SHOTS = ROOT / 'docs' / 'screenshots-v1.5' / 'document'


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    fixture = json.loads((ROOT/'work/v15stress/fixtures.json').read_text())
    metadata = json.loads((ROOT/'work/v15stress/fixtures-metadata.json').read_text())
    pending = fixture['pending']['work_id']
    returned = fixture['returned']['work_id']
    published = metadata['metadata_history']['work_id']
    report = {'checks': [], 'javascript_errors': [], 'screenshots': [], 'failures': []}
    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=shutil.which('chromium'), headless=True, args=['--no-sandbox'])
        pages = {role: browser.new_page(viewport={'width': 1440, 'height': 1100}) for role in ('student', 'moderator', 'curator', 'guest')}
        for page in pages.values():
            page.set_default_timeout(20000)
            page.on('pageerror', lambda error: report['javascript_errors'].append(str(error)))

        def go(page, path):
            response = page.goto(BASE+path)
            assert response and response.status == 200, (path, response.status if response else None)
            page.evaluate('document.fonts.ready')

        for role in ('student', 'moderator', 'curator'):
            page = pages[role]
            go(page, '/accounts/login/')
            page.locator('#id_username').fill(role+'@example.test')
            page.locator('#id_password').fill('Demo-Archive-2027!')
            page.locator('main button[type=submit]').click()
            if role != 'curator':
                go(page, '/accounts/divisions/')
                select = page.locator('#id_division')
                if select.count():
                    options = select.locator('option').evaluate_all('(els)=>els.filter(e=>e.value).map(e=>({value:e.value,text:e.textContent}))')
                    select.select_option(next(e['value'] for e in options if 'гуманитар' in e['text'].lower()))
                    page.get_by_role('button', name='Открыть раздел', exact=True).click()
        go(pages['student'], '/research/'+returned+'/')
        restore = pages['student'].locator('a[href$="/restore-review/"]').first.get_attribute('href')
        cases = [
            ('student', 'submit', '/research/'+returned+'/submit/'),
            ('student', 'recall', '/research/'+pending+'/recall/'),
            ('student', 'restore', restore),
            ('curator', 'visibility', '/research/'+published+'/visibility/'),
        ]
        for role, name, path in cases:
            page = pages[role]
            go(page, path)
            for width in (1440, 390, 320):
                page.set_viewport_size({'width': width, 'height': 1100 if width == 1440 else 844})
                metrics = page.evaluate(GEOMETRY)
                form = page.locator('main form')
                assert form.locator('input[name=csrfmiddlewaretoken]').count() == 1
                assert form.locator('input[type=hidden][name^=expected]').count() == 1
                assert form.locator('.field-checkbox .checkbox-row input[type=checkbox]').count() == 1
                rows = form.locator('.checkbox-row').evaluate_all('''els=>els.map(e=>{
                    const input=e.querySelector('input'),label=e.querySelector('label');
                    const a=input.getBoundingClientRect(),b=label.getBoundingClientRect();
                    return {id:input.id, label:label.htmlFor, delta:Math.abs(a.top-b.top), line:parseFloat(getComputedStyle(label).lineHeight)};
                })''')
                assert all(row['id']==row['label'] and row['delta']<=row['line'] for row in rows), rows
                item = {'role': role, 'page': name, 'width': width, **metrics}
                report['checks'].append(item)
                if metrics['issues']:
                    report['failures'].append(item)

        shots = [
            ('student', 'new-editor', '/research/new/', '.editor-section', None),
            ('student', 'returned-detail-history', '/research/'+returned+'/', 'article.history-item', 'history'),
            ('moderator', 'decision', '/research/'+pending+'/decision/', '.document-review-metadata', None),
            ('moderator', 'decision-errors', '/research/'+pending+'/decision/', '.document-review-metadata', 'errors'),
            ('guest', 'publication', '/research/public/'+published+'/', 'main h1', None),
        ]
        for role, name, path, selector, action in shots:
            page = pages[role]
            page.set_viewport_size({'width': 1440, 'height': 1100})
            go(page, path)
            if action == 'history':
                page.locator('details.history-item').evaluate_all('(els)=>els.forEach(e=>e.open=true)')
            elif action == 'errors':
                page.locator('#id_review_title').fill('')
                page.locator('#id_action').select_option('CHANGES_REQUESTED')
                page.locator('main form').evaluate('(e)=>e.noValidate=true')
                page.get_by_role('button', name='Сохранить подтверждённое решение', exact=True).click()
                assert page.locator('.errorlist').count() >= 2
            for width in (1440, 390):
                page.set_viewport_size({'width': width, 'height': 1100 if width == 1440 else 844})
                target = page.locator(selector).last if action == 'history' else page.locator(selector).first
                destination = SHOTS/f'{role}-{name}-{width}.jpg'
                target.screenshot(path=str(destination), type='jpeg', quality=78, style='.site-header,.dashboard-return,.skip-link{visibility:hidden!important}')
                report['screenshots'].append(str(destination.relative_to(ROOT)))
        assert not report['failures'], report['failures']
        assert not report['javascript_errors'], report['javascript_errors']
        report['status'] = 'passed'
        (OUT/'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
        browser.close()
    print(json.dumps({'status': report['status'], 'checks': len(report['checks']), 'screenshots': len(report['screenshots']), 'javascript_errors': report['javascript_errors']}))


if __name__ == '__main__':
    run()
