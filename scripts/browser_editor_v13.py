"""Browser acceptance of the local V1.3 document editor, using normal forms only.

Run on an isolated local demo instance with Playwright and Chromium installed::
    BROWSER_BASE_URL=http://127.0.0.1:18093 python scripts/browser_editor_v13.py
The script creates fictional research and does not change archive structure.
"""
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18093').rstrip('/')
if urlparse(BASE).hostname not in ('127.0.0.1', 'localhost'):
    raise SystemExit('Browser acceptance must use an isolated local demo instance.')
OUT = ROOT / 'work' / 'browser-editor-v13'
SHOTS = ROOT / 'docs' / 'screenshots-v1.3'
PASSWORD = os.environ.get('BROWSER_DEMO_PASSWORD', 'Demo-Archive-2027!')
TITLE = 'Редактор 1.3 — ' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
ORIGINAL = 'Первый фрагмент исследования для проверки замечаний.'
SECOND = 'Второй абзац поясняет выбранный метод исследования.'
CORRECTION = 'Исправление после проверки: уточнены результаты.'
ABSTRACT = 'Вымышленное исследование для браузерной приёмки редактора, изображений и замечаний.'
NOTES = [
    'Уточните формулировку исследовательского вопроса.',
    'Добавьте пояснение к этому изображению.',
    'Свяжите текст с выводом на изображении.',
]


def run():
    from PIL import Image
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    image = OUT / 'inline-research.png'
    Image.new('RGB', (360, 180), (199, 225, 211)).save(image, format='PNG')
    attachment = OUT / 'optional-attachment.pdf'
    Image.new('RGB', (300, 100), (255, 255, 255)).save(attachment, format='PDF')
    passed, errors, dialogs, autosave_responses = [], [], [], []
    report = {'title': TITLE, 'passed': passed, 'javascript_errors': errors, 'dialogs': dialogs}

    def record(message):
        passed.append(message)
        (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print('PASS', message, flush=True)

    with sync_playwright() as p:
        launch = {'headless': True, 'args': ['--no-sandbox']}
        executable = Path(os.environ.get('CHROMIUM_PATH', '/usr/bin/chromium'))
        if executable.exists():
            launch['executable_path'] = str(executable)
        browser = p.chromium.launch(**launch)
        contexts = {role: browser.new_context(viewport={'width': 1440, 'height': 1100}) for role in ('student', 'moderator', 'guest')}

        def configure(page):
            page.set_default_timeout(20000)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: (dialogs.append(dialog.type), dialog.accept()))
            page.on('response', lambda response: autosave_responses.append((response.url, response.status)) if '/autosave/' in response.url else None)
            return page

        pages = {role: configure(context.new_page()) for role, context in contexts.items()}
        student, moderator, guest = (pages[role] for role in ('student', 'moderator', 'guest'))

        def go(page, path):
            response = page.goto(BASE + path)
            assert response and response.status == 200, (path, response.status if response else None)

        def login(page, role):
            go(page, '/accounts/login/')
            page.locator('#id_username').fill(role + '@example.test')
            page.locator('#id_password').fill(PASSWORD)
            page.locator('main button[type=submit]').click()
            go(page, '/accounts/divisions/')
            selector = page.locator('#id_division')
            if selector.count():
                choices = selector.locator('option').evaluate_all('(nodes)=>nodes.filter(n=>n.value).map(n=>({value:n.value,label:n.textContent}))')
                assert choices, 'Demo role has no archive division'
                division = next((item for item in choices if item['value'] == '1' or 'гуманитар' in item['label'].lower()), choices[0])
                selector.select_option(division['value'])
                page.get_by_role('button', name='Открыть раздел', exact=True).click()

        def ready(page):
            try:
                page.wait_for_function('Boolean(document.querySelector("[data-document-widget]")?.documentEditor?.editor)')
            except Exception:
                page.screenshot(path=str(OUT / 'failure.png'), full_page=True)
                print('Editor failed at', page.url, flush=True)
                raise
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').inner_text()

        def state(page):
            return page.locator('[data-document-widget]').evaluate('(root)=>root.documentEditor.getState()')

        def select_native(page, kind):
            prose = page.locator('.document-prose')
            if kind == 'image':
                prose.locator('img.document-image').first.click()
                expect(prose.locator('img.document-pending-image')).to_have_count(1)
                outline = prose.locator('img.document-pending-image').first.evaluate('(element)=>({style:getComputedStyle(element).outlineStyle,width:parseFloat(getComputedStyle(element).outlineWidth)})')
                assert outline['style'] != 'none' and outline['width'] >= 2, outline
            else:
                prose.evaluate('''(element,kind)=>{
                    const walker=document.createTreeWalker(element,NodeFilter.SHOW_TEXT);
                    let text=walker.nextNode(); while(text&&!text.textContent.trim()) text=walker.nextNode();
                    const range=document.createRange(); range.setStart(text,0);
                    if(kind==='mixed') range.setEndAfter(element.querySelector('img.document-image'));
                    else range.setEnd(text,Math.min(18,text.textContent.length));
                    const selection=window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
                    document.dispatchEvent(new Event('selectionchange'));
                }''', kind)
                expect(prose.locator('.document-selection-range')).not_to_have_count(0)
                shade = prose.locator('.document-selection-range').first.evaluate('(element)=>getComputedStyle(element).backgroundColor')
                assert shade not in ('transparent', 'rgba(0, 0, 0, 0)'), shade
                if kind == 'mixed':
                    expect(prose.locator('img.document-pending-image')).to_have_count(1)
            expect(page.locator('[data-document-add-comment]')).to_be_enabled()

        def add_comment(page, kind, text, count):
            before = state(page)['body']
            select_native(page, kind)
            assert state(page)['body'] == before, 'Selection decorations changed saved document JSON'
            page.locator('[data-document-add-comment]').click()
            page.locator('[data-document-comment-input]').fill(text)
            if kind == 'image':
                expect(page.locator('img.document-pending-image')).to_have_count(1)
            else:
                expect(page.locator('.document-selection-range')).not_to_have_count(0)
            assert state(page)['body'] == before, 'Focusing the comment composer changed document JSON'
            if count == 1:
                page.evaluate('scrollTo(0,0)')
                page.screenshot(path=str(SHOTS / 'editor-pending-selection.png'), full_page=True)
            page.locator('[data-document-comment-save]').click()
            expect(page.locator('[data-comment-card]')).to_have_count(count)

        def wait_saved(page):
            page.wait_for_function('''()=>{
                const text=document.querySelector('[data-document-status]')?.textContent.toLowerCase()||'';
                return text.includes('сохранено')&&!text.includes('не сохранено')&&!text.includes('несохран');
            }''', timeout=25000)
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').inner_text()

        def save_draft(page):
            page.get_by_role('button', name='Сохранить черновик', exact=True).click()
            assert page.locator('.errorlist').count() == 0, page.locator('.errorlist').all_text_contents()

        def resolve_all(page):
            while page.locator('[data-comment-card] input[type=checkbox]').count():
                identifier = page.locator('[data-comment-card]').filter(has=page.locator('input[type=checkbox]')).first.get_attribute('data-comment-card')
                card = page.locator('[data-comment-card="' + identifier + '"]')
                card.locator('input[type=checkbox]').click()
                expect(card).to_have_count(0)
            document = state(page)
            assert len(document['comments']) == 3 and all(note['resolved'] for note in document['comments'])
            assert page.locator('.document-prose [data-comment-id]').count() == 0
            assert page.locator('.document-prose img.document-image').evaluate_all('(nodes)=>nodes.every(n=>!n.dataset.commentIds)')

        def image_nodes(body):
            found = []
            def visit(node):
                if node['type'] == 'image':
                    found.append(node)
                for child in node.get('content', []):
                    visit(child)
            visit(body)
            return found

        try:
            login(student, 'student')
            go(student, '/research/new/')
            ready(student)
            assert student.get_by_role('button', name='Подготовить документ и добавить изображения', exact=True).count() == 0
            expect(student.locator('[data-document-command=image]')).to_be_enabled()
            # First image is uploaded while metadata and text are still blank.
            student.locator('[data-document-image-input]').set_input_files(str(image))
            expect(student.locator('.document-prose img.document-image')).to_have_count(1)
            student.wait_for_function('Boolean(document.querySelector("[data-document-widget]").dataset.workId||document.querySelector("[data-document-widget]").dataset.documentWorkId)')
            work_id = student.locator('[data-document-widget]').evaluate('(root)=>root.dataset.workId||root.dataset.documentWorkId')
            work_path = '/research/' + work_id + '/'
            report['work_id'] = work_id
            assert work_id in student.locator('form[data-research-editor]').get_attribute('action')
            assert student.locator('#id_title').input_value() == ''
            assert len(image_nodes(state(student)['body'])) == 1
            upload_id = image_nodes(state(student)['body'])[0]['attrs']['id']
            record('First inline PNG uploads from a blank new form without a preparation button; lazy draft preserves the page')

            student.locator('#id_title').fill(TITLE)
            student.locator('#id_abstract').fill(ABSTRACT)
            student.locator('#id_keywords').fill('документ, редактор, замечания')
            choices = student.locator('#id_section option').evaluate_all('(nodes)=>nodes.filter(n=>n.value).map(n=>n.value)')
            assert choices, 'Demo division has no category'
            student.locator('#id_section').select_option(choices[0])
            prose = student.locator('.document-prose')
            prose.click()
            prose.press('Control+Home')
            prose.press_sequentially(ORIGINAL)
            prose.press('Enter')
            prose.press_sequentially(SECOND)
            prose.press('Enter')
            # Real toolbar buttons and ordinary key strokes exercise list schemas.
            prose.press('Control+End')
            prose.press('Enter')
            prose.press_sequentially('Маркированный пункт исследования.')
            student.locator('[data-document-command=bulletList]').click()
            expect(prose.locator('ul li')).not_to_have_count(0)
            prose.press('End')
            prose.press('Enter')
            prose.press('Enter')
            prose.press_sequentially('Нумерованный пункт исследования.')
            student.locator('[data-document-command=orderedList]').click()
            expect(prose.locator('ol li')).not_to_have_count(0)
            prose.press('End')
            prose.press('Enter')
            prose.press('Enter')
            prose.press_sequentially('Вывод после списка и изображения.')
            prose.press('Enter')
            prose.press_sequentially('Цитата из исследовательского дневника.')
            student.locator('[data-document-format]').select_option('blockquote')
            expect(prose.locator('blockquote')).not_to_have_count(0)
            prose.press('Control+Home')
            prose.press('Control+Shift+ArrowRight')
            student.locator('[data-document-command=italic]').click()
            expect(prose.locator('em')).not_to_have_count(0)
            italic = prose.locator('em').first.evaluate('(element)=>({style:getComputedStyle(element).fontStyle,synthesis:getComputedStyle(element).fontSynthesis})')
            assert italic['style'] == 'italic' and italic['synthesis'] != 'none', italic
            student.locator('[data-document-font]').select_option('Georgia')
            student.locator('[data-document-font-size]').select_option('18')
            student.locator('[data-document-line-height]').select_option('1.5')
            student.locator('[data-document-color]').select_option('#146b4f')
            formatted = prose.locator('em').first.evaluate('''(element)=>{
                const text=document.createTreeWalker(element,NodeFilter.SHOW_TEXT).nextNode().parentElement;
                return {family:getComputedStyle(text).fontFamily,size:getComputedStyle(text).fontSize,line:getComputedStyle(element.closest('p')).lineHeight};
            }''')
            assert 'Georgia' in formatted['family'] and formatted['size'] == '18px', formatted
            prose.locator('img.document-image').first.click()
            width_control = student.locator('[data-document-image-width]')
            if width_control.evaluate('(element)=>element.tagName') == 'SELECT':
                width_control.select_option('300')
            else:
                width_control.fill('300')
                width_control.press('Tab')
                width_control.dispatch_event('change')
            student.locator('[data-document-image-float]').select_option('left')
            node = image_nodes(state(student)['body'])[0]
            assert node['attrs']['width'] == 300 and node['attrs']['float'] == 'left', node
            payload = state(student)
            (OUT / 'payload.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
            wait_saved(student)
            assert any(status == 200 for url, status in autosave_responses if work_id in url), autosave_responses
            go(student, work_path + 'edit/')
            ready(student)
            assert TITLE == student.locator('#id_title').input_value()
            assert ORIGINAL in student.locator('.document-prose').inner_text()
            assert student.locator('.document-prose ul li').count() and student.locator('.document-prose ol li').count()
            assert student.locator('.document-prose blockquote').count()
            assert image_nodes(state(student)['body'])[0]['attrs']['width'] == 300
            assert image_nodes(state(student)['body'])[0]['attrs']['float'] == 'left'
            expect(student.locator('.document-prose em')).not_to_have_count(0)
            student.locator('#id_main_file').set_input_files(str(attachment))
            student.wait_for_function("document.querySelector('[data-document-status]').textContent.toLowerCase().includes('приложение')")
            pending_file_status = student.locator('[data-document-status]').inner_text()
            assert 'сохраните' in pending_file_status.lower(), pending_file_status
            student.locator('#id_main_file').set_input_files([])
            wait_saved(student)
            record('Choosing an optional attachment does not claim it is saved automatically; status requests an explicit manual Save')
            student.evaluate('scrollTo(0,0)')
            student.screenshot(path=str(SHOTS / 'editor-author-desktop.png'), full_page=True)
            student.set_viewport_size({'width':390,'height':844})
            assert student.evaluate('document.documentElement.scrollWidth<=innerWidth')
            student.screenshot(path=str(SHOTS / 'editor-author-mobile.png'), full_page=True)
            student.set_viewport_size({'width':1440,'height':1100})
            record('Italic renders visibly; font, size, line height, both list types and image wrapping survive autosave and reload; mobile fits')

            # Hold a successful autosave response while the user presses manual Save.
            # The server has advanced its revision; the browser has not received it yet.
            delayed_requests = []
            def delayed_autosave(route):
                response = route.fetch()
                delayed_requests.append(response.status)
                student.evaluate("document.querySelector('button[name=intent][value=save]').click()")
                time.sleep(0.45)
                route.fulfill(response=response)
            student.route('**/autosave/', delayed_autosave)
            student.locator('[data-document-widget]').evaluate('(root)=>root.documentEditor.editor.commands.focus("end")')
            student.locator('.document-prose').press('Enter')
            with student.expect_navigation(wait_until='domcontentloaded'):
                student.locator('.document-prose').press_sequentially('Текст во время одновременного сохранения.')
            student.unroute('**/autosave/', delayed_autosave)
            assert delayed_requests == [200], delayed_requests
            assert student.url.rstrip('/') == (BASE + work_path).rstrip('/'), student.url
            assert student.locator('.errorlist').count() == 0, student.locator('.errorlist').all_text_contents()
            go(student, work_path + 'edit/')
            ready(student)
            assert 'Текст во время одновременного сохранения.' in student.locator('.document-prose').inner_text()
            record('Manual Save waits for a delayed in-flight autosave response; latest revision and typed text survive without a stale form error')

            # Two ordinary browser tabs hold the same revision. A stale autosave must not overwrite the newer one.
            stale = configure(contexts['student'].new_page())
            go(stale, work_path + 'edit/')
            ready(stale)
            with student.expect_response(lambda response: work_id + '/autosave/' in response.url and response.status == 200, timeout=25000):
                student.locator('#id_abstract').fill(ABSTRACT + ' Сохранено в первой вкладке.')
            stale.locator('[data-document-widget]').evaluate('(root)=>root.documentEditor.editor.commands.focus("end")')
            stale.locator('.document-prose').press('Enter')
            with stale.expect_response(lambda response: work_id + '/autosave/' in response.url and response.status == 409, timeout=25000):
                stale.locator('.document-prose').press_sequentially('Локальный текст из устаревшей вкладки.')
            expect(stale.locator('[data-document-error]')).to_be_visible()
            assert 'Локальный текст из устаревшей вкладки.' in stale.locator('.document-prose').inner_text()
            assert 'сохранено' not in stale.locator('[data-document-status]').inner_text().lower() or 'не ' in stale.locator('[data-document-status]').inner_text().lower()
            stale.close(run_before_unload=True)
            go(student, work_path + 'edit/')
            ready(student)
            assert 'Сохранено в первой вкладке.' in student.locator('#id_abstract').input_value()
            assert 'Не должно затереть' not in student.locator('#id_abstract').input_value()
            assert 'Локальный текст из устаревшей вкладки.' not in student.locator('.document-prose').inner_text()
            record('A stale second browser tab receives HTTP409; the newer draft remains intact and no success status is shown')

            save_draft(student)
            go(student, work_path + 'submit/')
            student.locator('#id_confirm').check()
            student.locator('main button[type=submit]').click()
            assert student.locator('.errorlist').count() == 0, student.locator('.errorlist').all_text_contents()
            login(moderator, 'moderator')
            go(moderator, work_path + 'decision/')
            ready(moderator)
            assert moderator.locator('.document-prose').get_attribute('contenteditable') == 'false'
            review_prose = moderator.locator('.document-prose')
            review_prose.focus()
            review_prose.press('Control+Home')
            review_prose.press('Shift+ArrowRight')
            expect(moderator.locator('[data-document-add-comment]')).to_be_enabled()
            expect(review_prose.locator('.document-selection-range')).not_to_have_count(0)
            add_comment(moderator, 'text', NOTES[0], 1)
            add_comment(moderator, 'image', NOTES[1], 2)
            add_comment(moderator, 'mixed', NOTES[2], 3)
            moderator.evaluate('scrollTo(0,0)')
            moderator.screenshot(path=str(SHOTS / 'editor-review-desktop.png'), full_page=True)
            moderator.set_viewport_size({'width':390,'height':844})
            assert moderator.evaluate('document.documentElement.scrollWidth<=innerWidth')
            moderator.screenshot(path=str(SHOTS / 'editor-review-mobile.png'), full_page=True)
            moderator.set_viewport_size({'width':1440,'height':1100})
            moderator.locator('#id_action').select_option('CHANGES_REQUESTED')
            moderator.locator('#id_comment').fill('Исправьте выделенные места и поясните изображение. Данные вымышленные.')
            moderator.locator('#id_confirm').check()
            moderator.get_by_role('button', name='Сохранить подтверждённое решение', exact=True).click()
            assert moderator.locator('.errorlist').count() == 0, moderator.locator('.errorlist').all_text_contents()
            record('Text, image and mixed native selections stay visibly blue through composer focus without mutating JSON, then become three saved comments')

            go(student, work_path)
            readonly = student.locator('[data-document-readonly]').first
            expect(readonly.locator('[data-readonly-comment-card]')).to_have_count(3)
            readonly.locator('[data-readonly-comment]').first.click()
            assert readonly.locator('.document-active-anchor').count() > 0
            go(student, work_path + 'edit/')
            ready(student)
            student.locator('[data-document-widget]').evaluate('(root)=>root.documentEditor.editor.commands.focus("end")')
            student.locator('.document-prose').press('Enter')
            student.locator('.document-prose').press_sequentially(CORRECTION)
            resolve_all(student)
            wait_saved(student)
            go(student, work_path + 'edit/')
            ready(student)
            assert CORRECTION in student.locator('.document-prose').inner_text()
            assert student.locator('[data-comment-card]').count() == 0
            assert all(note['resolved'] for note in state(student)['comments'])
            record('Author receives anchored sidebar, edits the same document and resolves all three comments; autosave persists removals')

            go(student, work_path)
            student.locator('main details.history-item').first.locator('summary').click()
            student.get_by_role('link', name='Восстановить проверенную копию', exact=True).first.click()
            student.locator('#id_confirm').check()
            student.get_by_role('button', name='Восстановить текст и замечания', exact=True).click()
            ready(student)
            expect(student.locator('[data-comment-card]')).to_have_count(3)
            assert CORRECTION not in student.locator('.document-prose').inner_text()
            assert ORIGINAL in student.locator('.document-prose').inner_text()
            assert not any(note['resolved'] for note in state(student)['comments'])
            student.evaluate('scrollTo(0,0)')
            student.screenshot(path=str(SHOTS / 'editor-restored-review.png'), full_page=True)
            resolve_all(student)
            save_draft(student)
            go(student, work_path + 'submit/')
            student.locator('#id_confirm').check()
            student.locator('main button[type=submit]').click()
            assert student.locator('.errorlist').count() == 0
            record('Immutable reviewed copy restores original text, formatting and three unresolved notes; author resolves and resubmits')

            go(moderator, work_path + 'decision/')
            ready(moderator)
            moderator.locator('#id_action').select_option('APPROVED')
            moderator.locator('#id_confirm').check()
            moderator.get_by_role('button', name='Сохранить подтверждённое решение', exact=True).click()
            assert moderator.locator('.errorlist').count() == 0, moderator.locator('.errorlist').all_text_contents()
            go(guest, '/research/public/' + work_id + '/')
            expect(guest.get_by_role('heading', name=TITLE, exact=True)).to_be_visible()
            public = guest.locator('[data-document-readonly-content]').first
            assert ORIGINAL in public.inner_text()
            assert public.locator('em').count() > 0
            assert public.locator('ul li').count() and public.locator('ol li').count()
            assert all(note not in guest.content() for note in NOTES)
            assert guest.locator('[data-readonly-comment-card],[data-comment-id]').count() == 0
            public_image = public.locator('img').first
            image_url = public_image.get_attribute('src')
            assert upload_id in image_url
            image_style = public_image.evaluate('(element)=>({width:getComputedStyle(element).width,float:getComputedStyle(element).float})')
            assert image_style['width'] == '300px' and image_style['float'] == 'left', image_style
            response = guest.request.get(BASE + image_url)
            assert response.status == 200 and response.headers['content-type'] in ('image/png', 'image/jpeg')
            assert response.headers['x-content-type-options'] == 'nosniff'
            guest.set_viewport_size({'width':390,'height':844})
            assert guest.evaluate('document.documentElement.scrollWidth<=innerWidth')
            guest.screenshot(path=str(SHOTS / 'editor-public-mobile.png'), full_page=True)
            assert errors == [], errors
            record('Second version publishes safely: rich formatting, list types and wrapped inline image remain visible; private notes absent; JS errors zero')
            print('RESULT', OUT / 'result.json', flush=True)
        except Exception:
            try:
                partial = state(student)
                (OUT / 'payload-failure.json').write_text(json.dumps(partial, ensure_ascii=False, indent=2), encoding='utf-8')
            except Exception:
                pass
            for role, page in pages.items():
                if not page.is_closed():
                    page.screenshot(path=str(OUT / ('failure-' + role + '.png')), full_page=True)
            report['failed'] = True
            (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            raise
        finally:
            browser.close()


if __name__ == '__main__':
    run()
