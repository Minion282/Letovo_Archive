"""Local browser acceptance of immutable moderator proposals and author consent."""
import copy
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
assert urlparse(BASE).hostname in ('localhost', '127.0.0.1')
OUT = ROOT / 'work' / 'suggestions-v17'
PASSWORD = 'Demo-Archive-2027!'
TEXT = 'Исходная фраза для замены. Удалить меня. 😀 Финал.'


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {'status': 'running', 'passed': [], 'javascript_errors': []}

    def record(message):
        report['passed'].append(message)
        (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print('PASS', message, flush=True)

    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=shutil.which('chromium'), headless=True, args=['--no-sandbox'])
        contexts = {name: browser.new_context(viewport={'width': 1440, 'height': 1100}, permissions=['clipboard-read', 'clipboard-write']) for name in ('student', 'moderator', 'guest')}
        pages = {name: context.new_page() for name, context in contexts.items()}
        student, moderator, guest = [pages[name] for name in ('student', 'moderator', 'guest')]
        for page in pages.values():
            page.set_default_timeout(20000)
            page.on('pageerror', lambda error: report['javascript_errors'].append(str(error)))
            page.on('dialog', lambda dialog: dialog.accept())

        def go(page, path):
            response = page.goto(BASE + path)
            assert response and response.status == 200, (path, response.status if response else None)

        def login(page, name):
            go(page, '/accounts/login/')
            page.locator('#id_username').fill(name + '@example.test')
            page.locator('#id_password').fill(PASSWORD)
            page.locator('main button[type=submit]').click()
            go(page, '/accounts/divisions/')
            if page.locator('#id_division').count():
                page.locator('#id_division').select_option('1')
                page.get_by_role('button', name='Открыть раздел', exact=True).click()

        def ready(page):
            page.wait_for_function('Boolean(document.querySelector("[data-document-widget]")?.documentEditor?.editor)')
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').text_content()

        def state(page):
            return page.locator('[data-document-widget]').evaluate('root=>root.documentEditor.getState()')

        def text(page):
            return page.locator('[data-document-widget]').evaluate('root=>root.documentEditor.editor.state.doc.textContent')

        def saved(page):
            page.wait_for_function('document.querySelector("[data-document-status]").textContent.includes("Сохранено автоматически") || !document.querySelector("[data-document-error]").hidden', timeout=30000)
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').text_content()

        def select_range(page, start, end):
            prose = page.locator('.document-prose')
            prose.click()
            prose.evaluate('''(element,[start,end])=>{const walker=document.createTreeWalker(element,NodeFilter.SHOW_TEXT);let node,offset=0,anchor,head;while(node=walker.nextNode()){if(!anchor&&offset+node.length>=start)anchor=[node,start-offset];if(offset+node.length>=end){head=[node,end-offset];break;}offset+=node.length;}getSelection().setBaseAndExtent(anchor[0],anchor[1],head[0],head[1]);}''', [start, end])
            page.wait_for_function('''([start,end])=>{const s=document.querySelector('[data-document-widget]').documentEditor.editor.state.selection;return s.from===start+1&&s.to===end+1;}''', arg=[start, end])

        def add_proposal(expected):
            expect(moderator.locator('[data-document-suggestion-input]')).to_have_value(expected)
            moderator.locator('[data-document-suggestion-save]').click()
            assert state(moderator)['body'] == original
            expect(moderator.locator('#id_action')).to_have_value('CHANGES_REQUESTED')

        try:
            login(student, 'student'); login(moderator, 'moderator')
            go(student, '/research/new/'); ready(student)
            student.locator('#id_title').fill('Предложения правок V1.7 ' + datetime.now(timezone.utc).strftime('%H%M%S'))
            student.locator('#id_abstract').fill('Проверка правок модератора, подтверждений и восстановления.')
            student.locator('#id_keywords').fill('редактор, правки')
            categories = student.locator('#id_section option').evaluate_all('items=>items.filter(item=>item.value).map(item=>item.value)')
            student.locator('#id_section').select_option(categories[0])
            student.locator('.document-prose').click()
            student.keyboard.type(TEXT)
            saved(student)
            work_id = re.search(r'/research/([0-9a-f-]+)/', student.url).group(1)
            report['work_id'] = work_id
            go(student, f'/research/{work_id}/submit/')
            student.locator('#id_confirm').check()
            student.get_by_role('button', name='Подтвердить отправку', exact=True).click()
            go(moderator, f'/research/{work_id}/decision/'); ready(moderator)
            original = state(moderator)['body']
            reviewed_version = moderator.locator('[name=version_pk]').input_value()

            moderator.locator('.document-prose').click()
            moderator.keyboard.press('Control+End')
            moderator.keyboard.type(' ДОБАВКА')
            add_proposal(' ДОБАВКА')
            select_range(moderator, 0, len('Исходная'))
            moderator.keyboard.type('Новая')
            add_proposal('Новая')
            start = TEXT.index('Удалить меня.')
            select_range(moderator, start, start + len('Удалить меня.'))
            moderator.keyboard.press('Backspace')
            add_proposal('')
            moderator.locator('.document-prose').click()
            moderator.keyboard.press('Control+Home')
            moderator.evaluate('navigator.clipboard.writeText("ВСТАВКА ")')
            moderator.keyboard.press('Control+v')
            add_proposal('ВСТАВКА ')
            notes = copy.deepcopy(state(moderator)['comments'])
            assert len(notes) == 4 and all(note['kind'] == 'suggestion' for note in notes)
            assert moderator.locator('.document-suggestion-insert').count() == 2
            record('Real Cyrillic typing, selection replacement, Backspace deletion and clipboard paste become four proposals; author JSON remains identical')

            # A pending composer is committed by the final form submission too.
            moderator.locator('[data-suggestion-card]').filter(has_text='Новая').get_by_role('button', name='Изменить', exact=True).click()
            moderator.locator('#id_comment').fill('Подтвердите четыре предложенные правки.')
            moderator.locator('#id_confirm').check()
            moderator.get_by_role('button', name='Сохранить подтверждённое решение', exact=True).click()
            assert not moderator.locator('.errorlist').count(), moderator.locator('.errorlist').all_text_contents()
            go(student, f'/research/{work_id}/edit/'); ready(student)
            assert state(student)['body'] == original
            assert len(state(student)['comments']) == 4
            go(student, f'/research/{work_id}/submit/')
            expect(student.get_by_role('button', name='Подтвердить отправку', exact=True)).to_be_disabled()
            go(student, f'/research/{work_id}/edit/'); ready(student)
            student.locator('.document-prose').click(); student.keyboard.press('Control+Home'); student.keyboard.type('АВТОР ')
            saved(student)
            current = state(student)['comments']
            for source, mapped in zip(notes, current):
                assert source['suggestion'] == mapped['suggestion']
                assert mapped['position']['from'] == source['position']['from'] + len('АВТОР ')
            student.reload(); ready(student)
            replacement = next(note for note in current if note['suggestion']['text'] == 'Новая')
            student.locator(f'[data-document-accept-suggestion="{replacement["id"]}"]').click()
            assert 'Новая фраза' in text(student)
            while student.locator('[data-document-accept-suggestion]').count():
                student.locator('[data-document-accept-suggestion]').first.click()
            saved(student)
            assert text(student) == 'АВТОР ВСТАВКА Новая фраза для замены.  😀 Финал. ДОБАВКА', text(student)
            assert all(note['resolved'] for note in state(student)['comments'])
            student.reload(); ready(student)
            assert not student.locator('[data-document-accept-suggestion]').count()
            record('Student edits map all UTF-16 anchors without altering proposals; explicit acceptance applies replacements atomically, maps other proposals and persists resolved state')

            go(student, f'/research/{work_id}/')
            readonly = student.locator('.reviewed-copy').filter(has_text='Подтвердите четыре предложенные правки.').first
            expect(readonly).to_contain_text('Новая')
            expect(readonly).to_contain_text('Исходная')
            assert not readonly.locator('.document-suggestion-card button').count()
            go(student, f'/research/{work_id}/versions/{reviewed_version}/restore-review/')
            student.locator('#id_confirm').check()
            student.get_by_role('button', name='Восстановить текст и замечания', exact=True).click()
            go(student, f'/research/{work_id}/edit/'); ready(student)
            assert state(student)['body'] == original
            assert state(student)['comments'] == notes
            while student.locator('[data-document-accept-suggestion]').count():
                student.locator('[data-document-accept-suggestion]').first.click()
            saved(student)
            go(student, f'/research/{work_id}/submit/')
            student.locator('#id_confirm').check()
            student.get_by_role('button', name='Подтвердить отправку', exact=True).click()
            go(moderator, f'/research/{work_id}/decision/'); ready(moderator)
            moderator.locator('#id_action').select_option('APPROVED'); moderator.locator('#id_confirm').check()
            moderator.get_by_role('button', name='Сохранить подтверждённое решение', exact=True).click()
            go(guest, f'/research/public/{work_id}/')
            expect(guest.locator('[data-document-readonly-content]')).to_contain_text('Новая фраза')
            assert not guest.locator('[data-readonly-comment-card],.document-suggestion-card,.document-suggestion-insert,.document-suggestion-range').count()
            assert report['javascript_errors'] == [], report['javascript_errors']
            record('Saved review shows original quotes and proposals without dead buttons; restore reinstates source plus pending consent, and final publication exposes accepted text without private notes')
            report['status'] = 'passed'
        except Exception as error:
            report['status'] = 'failed'; report['failure'] = repr(error)
            for name, page in pages.items():
                page.screenshot(path=str(OUT / f'failure-{name}.png'), full_page=True)
            raise
        finally:
            (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
            browser.close()


if __name__ == '__main__':
    run()
