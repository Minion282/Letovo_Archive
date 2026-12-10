"""Existing editor acceptance on an isolated local demo database.

BROWSER_BASE_URL=http://127.0.0.1:18147 python scripts/browser_editor_v186.py
Creates fictional drafts/reviews; uses only local demo accounts and normal forms.
"""
import copy
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18147').rstrip('/')
if urlparse(BASE).hostname not in ('localhost', '127.0.0.1'):
    raise SystemExit('Use an isolated local demo instance.')
OUT = ROOT / 'work' / 'editor-v186'
PASSWORD = os.environ.get('BROWSER_DEMO_PASSWORD', 'Demo-Archive-2027!')
TITLE = 'Аудит редактора 1.8.6 — ' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')


def nodes(body, kind):
    found = [body] if body.get('type') == kind else []
    for child in body.get('content', []):
        found.extend(nodes(child, kind))
    return found


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    image = OUT / 'inline.png'
    Image.new('RGB', (400, 250), (112, 164, 207)).save(image)
    report = {'status': 'running', 'checks': [], 'javascript_errors': []}

    def record(text):
        report['checks'].append(text)
        (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print('PASS', text, flush=True)

    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=shutil.which('chromium'), headless=True, args=['--no-sandbox'])
        contexts = {role: browser.new_context(viewport={'width': 1440, 'height': 1100}, permissions=['clipboard-read', 'clipboard-write']) for role in ('student', 'moderator')}
        pages = {role: context.new_page() for role, context in contexts.items()}
        student, moderator = pages.values()
        accept_dialog = lambda dialog: dialog.accept()
        for page in pages.values():
            page.set_default_timeout(20000)
            page.on('pageerror', lambda error: report['javascript_errors'].append(str(error)))
            page.on('dialog', accept_dialog)

        def go(page, path):
            response = page.goto(BASE + path)
            assert response and response.status == 200, (path, response.status if response else None)

        def ready(page):
            page.wait_for_function('!!document.querySelector("[data-document-widget]")?.documentEditor?.editor')
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').text_content()

        def login(page, role):
            go(page, '/accounts/login/')
            page.locator('#id_username').fill(role + '@example.test')
            page.locator('#id_password').fill(PASSWORD)
            page.get_by_role('button', name='Войти', exact=True).click()
            go(page, '/accounts/divisions/')
            select = page.locator('#id_division')
            if select.count():
                choices = select.locator('option').evaluate_all('(ns)=>ns.filter(n=>n.value).map(n=>({value:n.value,label:n.textContent}))')
                select.select_option(next((item['value'] for item in choices if 'гуманитар' in item['label'].lower()), choices[0]['value']))
                page.get_by_role('button', name='Открыть раздел', exact=True).click()

        def ev(page, code, arg=None):
            return page.evaluate('(arg)=>{const e=document.querySelector("[data-document-widget]").documentEditor.editor;' + code + '}', arg)

        def state(page):
            return page.locator('[data-document-widget]').evaluate('root=>root.documentEditor.getState()')

        def fresh(page, body=None, select=True):
            body = body or {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Альфа Бета Гамма'}]}]}
            ev(page, 'e.commands.setContent(arg);', body)
            if select:
                ev(page, 'e.commands.setTextSelection({from:1,to:6});')

        def saved(page):
            page.evaluate('()=>{document.querySelector("[data-document-widget]").documentEditor.save();}')
            page.wait_for_function('''()=>{const s=document.querySelector('[data-document-status]')?.textContent||'';
                return s.includes('Сохранено автоматически')||!document.querySelector('[data-document-error]').hidden;}''', timeout=30000)
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').text_content()

        def select(page, start, end):
            ev(page, '''e.commands.setTextSelection({from:arg[0],to:arg[1]});e.view.dom.focus();
                const a=e.view.domAtPos(arg[0]),b=e.view.domAtPos(arg[1]);
                getSelection().setBaseAndExtent(a.node,a.offset,b.node,b.offset);
                document.dispatchEvent(new Event('selectionchange'));''', [start, end])

        def text_range(page, text):
            return ev(page, '''let result;e.state.doc.descendants((node,pos)=>{
                if(node.isText&&node.text.includes(arg)&&!result){const from=pos+node.text.indexOf(arg);result=[from,from+arg.length];}
                });return result;''', text)

        def strip_comments(body):
            body = copy.deepcopy(body)
            for node in nodes(body, 'text'):
                node['marks'] = [mark for mark in node.get('marks', []) if mark['type'] != 'comment']
                if not node['marks']:
                    node.pop('marks')
            for node in nodes(body, 'image'):
                node['attrs']['commentIds'] = []
            def merge_text(node):
                if 'content' not in node:
                    return
                merged = []
                for child in node['content']:
                    merge_text(child)
                    if merged and child['type'] == merged[-1]['type'] == 'text' and child.get('marks') == merged[-1].get('marks'):
                        merged[-1]['text'] += child['text']
                    else:
                        merged.append(child)
                node['content'] = merged
            merge_text(body)
            return body

        try:
            login(student, 'student')
            login(moderator, 'moderator')
            go(student, '/research/new/')
            ready(student)
            student.locator('#id_title').fill(TITLE)
            student.locator('#id_abstract').fill('Вымышленная работа для проверки существующих инструментов документа.')
            student.locator('#id_keywords').fill('редактор, проверка')
            categories = student.locator('#id_section option').evaluate_all('(ns)=>ns.filter(n=>n.value).map(n=>n.value)')
            student.locator('#id_section').select_option(categories[0])
            topics = student.locator('#id_topic option').evaluate_all('(ns)=>ns.filter(n=>n.value).map(n=>n.value)')
            if topics:
                student.locator('#id_topic').select_option(topics[0])
            assert not student.locator('[data-document-command="taskList"],[data-document-list-start]').count()

            for mark in ('bold', 'italic', 'underline', 'strike', 'code'):
                fresh(student)
                student.locator(f'[data-document-command="{mark}"]').click()
                assert mark in [item['type'] for item in nodes(state(student)['body'], 'text')[0].get('marks', [])]
                assert nodes(state(student)['body'], 'text')[-1]['text'] == ' Бета Гамма'
                student.locator('[data-document-command="clearFormatting"]').click()
                assert all(not node.get('marks') for node in nodes(state(student)['body'], 'text'))
            fresh(student)
            student.locator('[data-document-command="italic"]').click()
            assert student.locator('.document-prose em').evaluate('(n)=>getComputedStyle(n).fontStyle') == 'italic'
            student.locator('[data-document-command="clearFormatting"]').click()
            student.locator('[data-document-command="code"]').click()
            sizes = student.locator('.document-prose code').evaluate('(n)=>[getComputedStyle(n).fontSize,getComputedStyle(n.parentElement).fontSize]')
            assert sizes[0] == sizes[1], sizes
            record('Five inline tools visibly format only the selection; clear formatting includes highlighting; italic and highlight retain typography')

            fresh(student)
            for value in ('Manrope', 'Arial', 'Georgia', 'Times New Roman', 'Courier New'):
                student.locator('[data-document-font]').select_option(value)
                assert nodes(state(student)['body'], 'text')[0]['marks'][0]['attrs']['fontFamily'] == value
            for value in (10, 12, 14, 16, 18, 20, 24, 28, 32, 36, 40):
                student.locator('[data-document-font-size]').select_option(str(value))
                assert nodes(state(student)['body'], 'text')[0]['marks'][0]['attrs']['fontSize'] == value
            for value in ('#172c25', '#146b4f', '#1d4ed8', '#b42318', '#9333a3', '#6b7280'):
                student.locator('[data-document-color]').select_option(value)
                assert nodes(state(student)['body'], 'text')[0]['marks'][0]['attrs']['color'] == value
            for value in ('left', 'center', 'right', 'justify'):
                student.locator('[data-document-alignment]').select_option(value)
                assert state(student)['body']['content'][0]['attrs']['textAlign'] == value
            for value in ('1', '1.15', '1.5', '2'):
                student.locator('[data-document-line-height]').select_option(value)
                assert state(student)['body']['content'][0]['attrs']['lineHeight'] == value
            for level in range(1, 7):
                student.locator('[data-document-format]').select_option('heading-' + str(level))
                assert state(student)['body']['content'][0]['attrs']['level'] == level
            for value in ('codeBlock', 'paragraph', 'blockquote', 'paragraph'):
                student.locator('[data-document-format]').select_option(value)
                assert state(student)['body']['content'][0]['type'] == value
            record('All fonts, sizes, colors, alignment, line heights, six heading levels, code block, quote and normal paragraph work without losing selection')

            fresh(student)
            student.locator('[data-document-command="link"]').click()
            student.locator('[data-document-link-input]').fill('javascript:alert(1)')
            student.locator('[data-document-link-apply]').click()
            expect(student.locator('[data-document-error]')).to_be_visible()
            student.locator('[data-document-link-input]').fill('https://letovo.ru/')
            student.locator('[data-document-link-apply]').click()
            assert student.locator('.document-prose a').get_attribute('href') == 'https://letovo.ru/'
            student.locator('[data-document-command="link"]').click()
            student.locator('[data-document-link-remove]').click()
            assert not student.locator('.document-prose a').count()
            record('Link editor preserves the selected range, rejects executable URLs, adds and removes a safe link')

            fresh(student, {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': label}]} for label in ('Первый', 'Второй')]})
            ev(student, 'e.commands.selectAll();')
            student.locator('[data-document-command="orderedList"]').click()
            for value in ('1', 'a', 'A', 'i', 'I'):
                student.locator('[data-document-list-style]').select_option(value)
                assert (student.locator('.document-prose > ol').get_attribute('type') or '1') == value
            student.locator('[data-document-list-style]').select_option('1')
            start, end = text_range(student, 'Второй')
            select(student, start, end)
            student.locator('[data-document-command="indent"]').click()
            assert student.locator('.document-prose ol ol').count() == 1
            student.locator('[data-document-command="outdent"]').click()
            assert student.locator('.document-prose > ol > li').count() == 2
            student.keyboard.press('Tab')
            assert student.locator('.document-prose ol ol').count() == 1
            student.keyboard.press('Shift+Tab')
            assert student.locator('.document-prose > ol > li').count() == 2
            student.locator('[data-document-command="bulletList"]').click()
            assert student.locator('.document-prose > ul > li').count() == 2
            record('Decimal, letter and Roman numbering plus toolbar/Tab indentation retain both list items and outdent without dropping numbering')

            for typed, selector in (('**Жирный** ', 'strong'), ('*Курсив* ', 'em'), ('~~Зачёркнутый~~ ', 's'), ('`Выделенный` ', 'code'), ('# Заголовок', 'h1'), ('> Цитата', 'blockquote')):
                fresh(student, {'type': 'doc', 'content': [{'type': 'paragraph'}]}, select=False)
                student.locator('.document-prose').click()
                student.keyboard.type(typed)
                assert student.locator('.document-prose ' + selector).count(), (typed, state(student))
            markdown = '# Заголовок\n\n**жирный** *курсив* ~~удалён~~ `выделение` [ссылка](https://letovo.ru/)\n\n> Цитата\n\n1. Один\n2. Два\n\n- Пункт\n- [x] Старый синтаксис\n\n| Слева | По центру | Справа |\n| :--- | :---: | ---: |\n| а | б | в |\n\n```python\nprint(1)\n```\n\n---\n\n![Подпись](https://example.test/remote.png)\n\n<script>alert(1)</script>'
            fresh(student, {'type': 'doc', 'content': [{'type': 'paragraph'}]}, select=False)
            student.locator('.document-prose').click()
            student.evaluate('(text)=>navigator.clipboard.writeText(text)', markdown)
            student.keyboard.press('Control+v')
            body = state(student)['body']
            assert all(nodes(body, kind) for kind in ('heading', 'blockquote', 'orderedList', 'bulletList', 'table', 'codeBlock', 'horizontalRule'))
            assert {'bold', 'italic', 'strike', 'code', 'link'} <= {mark['type'] for node in nodes(body, 'text') for mark in node.get('marks', [])}
            assert [node['attrs']['align'] for node in nodes(body, 'tableHeader')] == ['left', 'center', 'right']
            assert not nodes(body, 'image') and not nodes(body, 'taskList')
            assert '<script>alert(1)</script>' in ev(student, 'return e.state.doc.textContent;')
            record('Real Markdown typing and clipboard paste preserve formatting and table-cell alignment; HTML and external images stay text; no task creation')

            fresh(student, {'type': 'doc', 'content': [{'type': 'paragraph'}]}, select=False)
            student.locator('[data-document-command="table"]').click()
            panel = student.locator('[data-document-table-inspector]')
            expect(panel).to_be_visible()
            assert panel.evaluate('(n)=>!!n.closest(".document-sidebar")&&!n.hasAttribute("popover")')
            assert not panel.locator('[data-table-width],[data-table-unit],[data-table-step],[data-table-resize]').count()
            rows, cols = panel.locator('[data-table-rows]'), panel.locator('[data-table-columns]')
            rows.fill('7')
            assert student.locator('.document-prose tr').count() == 7
            student.locator('[data-document-command="undo"]').click()
            assert student.locator('.document-prose tr').count() == 3, (student.locator('.document-prose tr').count(), state(student))
            student.locator('[data-document-command="redo"]').click()
            assert student.locator('.document-prose tr').count() == 7
            cols.fill('5')
            assert student.locator('.document-prose tr').first.locator('td,th').count() == 5
            rows.fill('')
            assert student.locator('.document-prose tr').count() == 7
            rows.fill('0')
            rows.dispatch_event('change')
            assert rows.input_value() == '7'
            rows.fill('7')
            rows.dispatch_event('change')
            ev(student, '''let pos;e.state.doc.descendants((n,p)=>{if(n.type.name==='tableCell')pos=p+2;});e.view.dispatch(e.state.tr.insertText('Сохранить ячейку',pos));''')
            student.remove_listener('dialog', accept_dialog)
            student.once('dialog', lambda dialog: dialog.dismiss())
            rows.fill('2')
            assert rows.input_value() == '7' and student.locator('.document-prose tr').count() == 7
            student.once('dialog', lambda dialog: dialog.accept())
            rows.fill('2')
            assert student.locator('.document-prose tr').count() == 2
            student.locator('[data-document-command="undo"]').click()
            assert student.locator('.document-prose tr').count() == 7
            assert 'Сохранить ячейку' in ev(student, 'return e.state.doc.textContent;')
            student.locator('[data-document-command="redo"]').click()
            assert student.locator('.document-prose tr').count() == 2
            ratio = panel.locator('[data-table-column]').first
            ratio.fill('240')
            ratio.dispatch_event('change')
            assert nodes(state(student)['body'], 'tableHeader')[0]['attrs']['colwidth'] == [240]
            for value in ('left', 'center', 'right'):
                panel.locator('[data-table-alignment]').select_option(value)
                assert nodes(state(student)['body'], 'table')[0]['attrs']['align'] == value
            panel.screenshot(path=str(OUT / 'table-sidebar.png'))
            before_delete = state(student)['body']
            student.once('dialog', lambda dialog: dialog.dismiss())
            panel.locator('[data-table-delete]').click()
            assert state(student)['body'] == before_delete
            student.once('dialog', lambda dialog: dialog.accept())
            panel.locator('[data-table-delete]').click()
            assert not student.locator('.document-prose table').count()
            student.locator('[data-document-command="undo"]').click()
            assert state(student)['body'] == before_delete
            student.on('dialog', accept_dialog)
            record('Table sidebar uses immediate counts and pixel widths; empty/invalid input is safe; shrink/delete cancellation and confirmation work; each resize undoes independently and restores content')

            fresh(student, {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Текст для обтекания. ' * 80}]}]})
            ev(student, 'e.commands.setTextSelection(1);')
            student.locator('[data-document-command="image"]').click()
            student.locator('[data-document-insert-layout]').select_option('wrap')
            student.locator('[data-document-insert-side]').select_option('right')
            student.locator('[data-document-image-input]').set_input_files(str(image))
            image_dom = student.locator('.document-prose img[data-image-id]').first
            expect(image_dom).to_be_visible()
            props = student.locator('[data-document-image-description]')
            expect(props).to_be_visible()
            assert props.evaluate('(n)=>!!n.closest(".document-sidebar")&&!n.hasAttribute("popover")')
            props.locator('[data-document-image-width]').fill('100')
            props.locator('[data-document-image-width]').dispatch_event('change')
            expect(student.locator('[data-document-error]')).to_be_visible()
            props.locator('[data-document-image-width]').fill('280')
            props.locator('[data-document-image-width]').dispatch_event('change')
            expect(student.locator('[data-document-error]')).to_be_hidden()
            assert image_dom.evaluate('(n)=>getComputedStyle(n).float') == 'right'
            assert round(image_dom.bounding_box()['width']) == 280
            # Text below the first line still occupies the space beside the float.
            wrapping = image_dom.evaluate('''(img)=>{const p=img.parentElement,r=img.getBoundingClientRect(),t=[...p.childNodes].find(n=>n.nodeType===3&&n.textContent.length>100);const range=document.createRange();range.setStart(t,0);range.setEnd(t,t.length);return [...range.getClientRects()].filter(v=>v.top<r.bottom&&v.left<r.left&&v.width>0).length;}''')
            assert wrapping > 2, wrapping
            props.locator('[data-document-image-layout]').select_option('block')
            assert image_dom.evaluate('(n)=>[getComputedStyle(n).float,getComputedStyle(n).marginTop]') == ['none', '0px']
            props.locator('[data-document-image-layout]').select_option('wrap')
            props.locator('[data-document-image-float]').select_option('left')
            assert image_dom.evaluate('(n)=>getComputedStyle(n).float') == 'left'
            props.screenshot(path=str(OUT / 'image-sidebar.png'))
            student.locator('[data-document-image-input]').set_input_files(str(image))
            expect(student.locator('.document-prose img[data-image-id]')).to_have_count(2)
            props.locator('[data-document-image-close]').click()
            student.keyboard.type('Быстрый текст после изображения. ')
            assert student.locator('.document-prose img[data-image-id]').count() == 2
            image_attrs = nodes(state(student)['body'], 'image')[0]['attrs']
            student.set_viewport_size({'width': 390, 'height': 1000})
            student.locator('.document-prose img[data-image-id]').first.click()
            expect(props).to_be_visible()
            assert student.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
            assert props.evaluate('(n)=>getComputedStyle(n).position') == 'static'
            student.screenshot(path=str(OUT / 'mobile-sidebar.png'))
            student.set_viewport_size({'width': 1440, 'height': 1100})
            record('Image uploads expose the right sidebar immediately; left/right multi-line wrap, block mode, sizing, consecutive insertions and fast typing work; mobile fits')

            legacy = {'type': 'doc', 'content': [{'type': 'taskList', 'content': [{'type': 'taskItem', 'attrs': {'checked': True}, 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Старая задача'}]}]}]}]}
            fresh(student, legacy, select=False)
            assert nodes(state(student)['body'], 'taskItem')[0]['attrs']['checked'] is True
            assert not student.locator('[data-document-command="taskList"]').count()
            record('Legacy task documents retain their checked state without exposing task creation')

            source = {'type': 'doc', 'content': [
                {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Первый выбранный фрагмент и обычный текст.'}]},
                {'type': 'paragraph', 'content': [{'type': 'image', 'attrs': image_attrs}]},
                {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Второй выбранный фрагмент и текст вне замечания.'}]},
                {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'А😀Б. Исходная строка для исправления.'}]},
            ]}
            fresh(student, source, select=False)
            saved(student)
            work_id = re.search(r'/research/([0-9a-f-]+)/', student.url).group(1)
            report['work_id'] = work_id
            original = state(student)['body']
            student.reload()
            ready(student)
            assert state(student)['body'] == original
            student.get_by_role('button', name='Сохранить черновик', exact=True).click()
            assert not student.locator('.errorlist').count(), student.locator('.errorlist').all_text_contents()
            go(student, f'/research/{work_id}/edit/')
            ready(student)
            assert state(student)['body'] == original
            record('Text, image attrs and metadata survive automatic save, reload and the explicit draft save')

            go(student, f'/research/{work_id}/submit/')
            student.locator('#id_confirm').check()
            student.get_by_role('button', name='Подтвердить отправку', exact=True).click()
            go(moderator, f'/research/{work_id}/decision/')
            ready(moderator)
            for label in ('Первый выбранный', 'Второй выбранный'):
                select(moderator, *text_range(moderator, label))
                expect(moderator.locator('.document-selection-range').first).to_be_visible()
                assert moderator.locator('.document-selection-range').first.evaluate('(n)=>getComputedStyle(n).backgroundColor') == 'rgb(255, 241, 179)'
                moderator.locator('[data-document-capture-fragment]').click()
            moderator.locator('.document-prose img[data-image-id]').click()
            expect(moderator.locator('img.document-pending-image')).to_be_visible()
            assert moderator.locator('img.document-pending-image').evaluate('(n)=>getComputedStyle(n).outlineColor') == 'rgb(250, 195, 20)'
            assert state(moderator)['body'] == original
            moderator.locator('[data-document-add-comment]').click()
            moderator.locator('[data-document-comment-input]').fill('Уточните два фрагмента и пояснение к изображению.')
            assert state(moderator)['body'] == original
            moderator.screenshot(path=str(OUT / 'yellow-disjoint-pending.png'))
            moderator.locator('[data-document-comment-save]').click()
            annotated = state(moderator)['body']
            assert strip_comments(annotated) == strip_comments(original)
            assert len(state(moderator)['comments']) == 1
            assert len([n for n in nodes(annotated, 'text') if n.get('marks')]) == 2
            assert len(nodes(annotated, 'image')[0]['attrs']['commentIds']) == 1
            record('Two disjoint text fragments and an image share one yellow/gold comment; pending/composer focus never changes the source JSON')

            select(moderator, *text_range(moderator, 'Исходная'))
            moderator.keyboard.type('Уточнённая')
            expect(moderator.locator('[data-document-suggestion-input]')).to_have_value('Уточнённая')
            expect(moderator.locator('.document-suggestion-range')).to_be_visible()
            assert moderator.locator('.document-suggestion-range').first.evaluate('(n)=>getComputedStyle(n).backgroundColor') == 'rgb(220, 239, 252)'
            moderator.locator('[data-document-suggestion-save]').click()
            ev(moderator, 'const s=e.state.selection.constructor.atEnd(e.state.doc);e.view.dispatch(e.state.tr.setSelection(s));e.view.dom.focus();')
            moderator.keyboard.press('Control+End')
            moderator.keyboard.type(' Добавка')
            expect(moderator.locator('.document-suggestion-insert')).to_be_visible()
            assert moderator.locator('.document-suggestion-insert').first.evaluate('(n)=>getComputedStyle(n).color') == 'rgb(20, 50, 130)'
            moderator.locator('[data-document-suggestion-save]').click()
            # Nested proposals exercise lossless anchors through replacement
            # and ordinary author deletion, including after background saves.
            select(moderator, *text_range(moderator, 'ход'))
            moderator.keyboard.type('баз')
            moderator.locator('[data-document-suggestion-save]').click()
            assert state(moderator)['body'] == annotated
            moderator.screenshot(path=str(OUT / 'yellow-comments-blue-proposals.png'))
            moderator.locator('#id_comment').fill('Проверьте замечание и подтвердите три правки.')
            moderator.locator('#id_confirm').check()
            moderator.get_by_role('button', name='Подтвердить решение', exact=True).click()
            assert not moderator.locator('.errorlist').count(), moderator.locator('.errorlist').all_text_contents()
            go(student, f'/research/{work_id}/edit/')
            ready(student)
            assert state(student)['body'] == annotated
            assert student.locator('.document-prose mark[data-comment-id]').first.evaluate('(n)=>getComputedStyle(n).backgroundColor') == 'rgb(255, 241, 179)'
            assert student.locator('.document-suggestion-range').first.evaluate('(n)=>getComputedStyle(n).backgroundColor') == 'rgb(220, 239, 252)'
            assert len(state(student)['comments']) == 4
            record('Moderator replacement and insertion are blue/cyan annotations, never source edits; saved returned work preserves both palettes and all comments')

            before = state(student)
            select(student, *text_range(student, 'Исходная'))
            student.keyboard.press('Backspace')
            deleted = state(student)
            student.locator('[data-document-command="undo"]').click()
            assert state(student) == before
            student.locator('[data-document-command="redo"]').click()
            assert state(student) == deleted
            student.locator('[data-document-command="undo"]').click()
            assert state(student) == before
            saved(student)
            record('Ordinary author deletion of overlapping proposal anchors undoes and redoes with exact positions for both proposals')
            first = student.locator('[data-document-accept-suggestion]').first
            first.click()
            saved(student)
            accepted = state(student)
            student.locator('[data-document-command="undo"]').click()
            assert state(student) == before
            saved(student)
            student.locator('[data-document-command="redo"]').click()
            assert state(student) == accepted
            saved(student)
            student.reload()
            ready(student)
            assert state(student) == accepted
            record('Accept → autosave → Undo → autosave → Redo → autosave/reload restores the exact document and proposal states')

            note = next(item for item in state(student)['comments'] if item.get('kind') != 'suggestion')
            ev(student, '''const id=arg,ranges=[];e.state.doc.descendants((n,p)=>{
                if((n.isText&&n.marks.some(m=>m.type.name==='comment'&&m.attrs.id===id))
                  ||(n.type.name==='image'&&(n.attrs.commentIds||[]).includes(id)))ranges.push([p,p+n.nodeSize]);
                });let tr=e.state.tr;for(const [from,to] of ranges.reverse())tr=tr.delete(from,to);e.view.dispatch(tr);''', note['id'])
            card = student.locator(f'[data-comment-card="{note["id"]}"]')
            expect(card).to_contain_text('Фрагмент удалён или изменён')
            saved(student)
            student.reload()
            ready(student)
            expect(card).to_contain_text('Фрагмент удалён или изменён')
            assert not next(item for item in state(student)['comments'] if item['id'] == note['id'])['resolved']
            go(student, f'/research/{work_id}/submit/')
            expect(student.get_by_role('button', name='Подтвердить отправку', exact=True)).to_be_disabled()
            go(student, f'/research/{work_id}/edit/')
            ready(student)
            card.locator('input[type="checkbox"]').click()
            expect(card).to_have_count(0)
            saved(student)
            student.reload()
            ready(student)
            assert next(item for item in state(student)['comments'] if item['id'] == note['id'])['resolved']
            record('Deleting every ordinary comment anchor saves/reloads as pending, blocks submission, and clears only after the author confirms it')
            assert not report['javascript_errors'], report['javascript_errors']
            report['status'] = 'passed'
        except Exception as error:
            report['status'] = 'failed'
            report['failure'] = repr(error)
            for role, page in pages.items():
                page.screenshot(path=str(OUT / f'failure-{role}.png'), full_page=True)
            raise
        finally:
            (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            browser.close()


if __name__ == '__main__':
    run()
