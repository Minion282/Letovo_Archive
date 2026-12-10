"""Image insertion and contextual editor tools in an isolated local demo.

Uses ordinary typing, file pickers, clipboard/drop events and visible controls;
editor JSON is read only to verify retained content and the selected image id.
"""
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
from urllib.parse import urlparse

from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18107').rstrip('/')
if urlparse(BASE).hostname not in ('127.0.0.1', 'localhost'):
    raise SystemExit('Run only on an isolated local demo.')
OUT = ROOT / 'work' / 'browser-editor-v15'
SHOTS = ROOT / 'docs' / 'screenshots-v1.5'
PASSWORD = os.environ.get('BROWSER_DEMO_PASSWORD', 'Demo-Archive-2027!')
TITLE = 'Изображения и инструменты V1.5 — ' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')


def run():
    OUT.mkdir(parents=True, exist_ok=True); SHOTS.mkdir(parents=True, exist_ok=True)
    paths = []
    for number, color in enumerate([(183, 215, 205), (190, 202, 224), (225, 209, 183)], 1):
        path = OUT / f'figure-{number}.png'; Image.new('RGB', (480, 280), color).save(path); paths.append(path)
    wide = OUT / 'wide-figure.png'; Image.new('RGB', (1920, 1280), (188, 213, 205)).save(wide)
    report = {'title': TITLE, 'base_url': BASE, 'passed': [], 'javascript_errors': [], 'proof': {}}

    def save():
        (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))

    def record(message, **proof):
        report['passed'].append(message); report['proof'].update(proof); save(); print('PASS', message, flush=True)

    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=shutil.which('chromium'), headless=True, args=['--no-sandbox'])
        context = browser.new_context(viewport={'width': 1440, 'height': 1100}, permissions=['clipboard-read', 'clipboard-write'])
        page = context.new_page(); page.set_default_timeout(15000)
        page.on('pageerror', lambda error: report['javascript_errors'].append(str(error)))
        page.on('dialog', lambda dialog: dialog.accept())

        def go(path):
            response = page.goto(BASE + path); assert response and response.status == 200, (path, response.status if response else None)

        def state():
            return page.locator('[data-document-widget]').evaluate('r=>r.documentEditor.getState()')

        def images(body=None):
            result = []
            def walk(node):
                if node['type'] == 'image': result.append(node['attrs'])
                for child in node.get('content', []): walk(child)
            walk(body or state()['body']); return result

        def text(body=None):
            def walk(node): return node.get('text', '') + ''.join(walk(child) for child in node.get('content', []))
            return walk(body or state()['body'])

        def ready():
            page.wait_for_function('document.querySelector("[data-document-widget]")?.documentEditor?.editor')

        def settled():
            page.wait_for_function('!document.querySelector("[data-document-status]").textContent.includes("Загрузка")')

        def saved():
            page.wait_for_function('document.querySelector("[data-document-status]").textContent.includes("Сохранено автоматически")', timeout=25000)
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').text_content()

        def upload(files, layout='block'):
            page.get_by_role('button', name='Изображение', exact=True).click()
            page.locator('[data-document-insert-layout]').select_option(layout)
            with page.expect_file_chooser() as chooser: page.locator('[data-document-image-choose]').click()
            chooser.value.set_files([str(path) for path in files])
            settled()

        def selected_id():
            return page.locator('[data-document-widget]').evaluate('r=>r.documentEditor.editor.state.selection.node?.attrs?.id || null')

        def shot(name):
            page.evaluate('document.fonts.ready'); page.screenshot(path=str(SHOTS / name), full_page=False)

        panel = page.locator('[data-document-image-description]')
        prose = page.locator('.document-prose')
        try:
            go('/accounts/login/'); page.locator('#id_username').fill('student@example.test'); page.locator('#id_password').fill(PASSWORD); page.locator('main button[type=submit]').click()
            go('/accounts/divisions/'); page.locator('#id_division').select_option('1'); page.get_by_role('button', name='Открыть раздел', exact=True).click()
            go('/research/new/'); ready(); page.locator('#id_title').fill(TITLE)
            page.locator('#id_abstract').fill('Вымышленная работа для проверки изображений и инструментов редактора.')
            section = page.locator('#id_section option').evaluate_all('(nodes)=>nodes.find(n=>n.value)?.value')
            page.locator('#id_section').select_option(section); page.locator('#id_keywords').fill('изображения, редактор')
            prefix, suffix = 'До изображения. ', 'После изображения.'
            prose.click(); prose.press_sequentially(prefix + suffix); prose.press('Home')
            for _ in prefix: prose.press('ArrowRight')
            page.evaluate('window.imageEditorSession="session-before-upload"')
            upload([paths[0]])
            expect(prose.locator('img.document-image')).to_have_count(1); expect(panel).to_be_visible(); expect(panel).to_be_in_viewport()
            assert page.evaluate('window.imageEditorSession') == 'session-before-upload'
            body = state()['body']; contents = body['content'][0]['content']
            assert [item['type'] for item in contents] == ['text', 'image', 'text'], contents
            assert contents[0]['text'] == prefix and contents[2]['text'] == suffix
            first_id = images()[0]['id']; assert selected_id() == first_id
            report['work_id'] = page.url.rstrip('/').split('/')[-2]
            record('First upload at the caret immediately selects the image and opens visible tools without reload; text on both sides remains exact', first_image=first_id)

            page.locator('[data-document-image-alt]').fill('Схема исследовательского наблюдения.')
            page.locator('[data-document-image-width]').fill('240'); page.locator('[data-document-image-width]').press('Tab')
            page.locator('[data-document-image-layout]').select_option('wrap'); page.locator('[data-document-image-float]').select_option('right')
            current = images()[0]; assert current['width'] == 240 and current['layout'] == 'wrap' and current['float'] == 'right' and current['alt'] == 'Схема исследовательского наблюдения.', current
            assert selected_id() == first_id
            shot('editor-image-tools-desktop.png')
            page.locator('[data-document-image-close]').click(); expect(panel).to_be_hidden()
            prose.press_sequentially('Продолжение после картинки. '); assert len(images()) == 1
            prose.locator('img.document-image').click(); expect(panel).to_be_visible(); assert selected_id() == first_id
            page.keyboard.press('Escape'); expect(panel).to_be_hidden(); prose.locator('img.document-image').click(); expect(panel).to_be_visible()
            prose.press('Enter'); expect(panel).to_be_hidden(); prose.press_sequentially('Новый абзац после иллюстрации. ')
            assert len(images()) == 1 and 'Новый абзац после иллюстрации.' in text()
            prose.locator('img.document-image').click(); prose.press('ArrowLeft'); prose.press_sequentially('Перед картинкой. ')
            assert len(images()) == 1 and 'Перед картинкой.' in text()
            record('Width, wrapping, side and description edit the selected image immediately; Done, Escape, Enter and arrows return safely to text and the same image reopens its tools')

            prose.press('Control+End'); prose.press('Enter'); count = len(images()); upload([paths[1], paths[2]])
            expect(prose.locator('img.document-image')).to_have_count(count + 2); expect(panel).to_be_visible()
            ids = [image['id'] for image in images()]; assert len(ids) == len(set(ids)) == 3; assert selected_id() == ids[-1]
            page.locator('[data-document-image-width]').fill('300'); page.locator('[data-document-image-width]').press('Tab')
            assert images()[-1]['width'] == 300 and images()[0]['width'] == 240
            record('A batch keeps both images in order and opens tools for the last image; editing it leaves earlier images unchanged', image_ids=ids)

            page.locator('[data-document-image-close]').click(); prose.press('Control+End'); prose.press('Enter'); saved()
            before = state()['body']; count = len(images())
            upload_url = page.locator('[data-document-widget]').get_attribute('data-image-upload-url')
            page.route(BASE + upload_url, lambda route: route.fulfill(status=503, content_type='application/json', body=json.dumps({'error': 'Временная ошибка загрузки. Повторите попытку.'})))
            upload([paths[0]])
            expect(page.locator('[data-document-error]')).to_contain_text('Временная ошибка загрузки')
            assert state()['body'] == before and len(images()) == count
            prose.press_sequentially('Текст сохраняется после ошибки изображения. ')
            page.wait_for_function('document.querySelector("[data-document-status]").textContent.includes("Сохранено автоматически")', timeout=25000)
            expect(page.locator('[data-document-error]')).to_contain_text('Временная ошибка загрузки')
            page.unroute(BASE + upload_url); upload([paths[0]])
            expect(prose.locator('img.document-image')).to_have_count(count + 1); expect(panel).to_be_visible()
            page.locator('[data-document-image-close]').click(); prose.press_sequentially('Текст после повторной загрузки. ')
            assert len(images()) == count + 1
            record('A failed upload leaves the document untouched; retry works at the saved caret and continued typing keeps the image')

            # The operating-system clipboard is written through the browser API,
            # then an ordinary Ctrl+V reaches the editor as a real image paste.
            prose.press('Control+End'); prose.press('Enter'); count = len(images())
            payload = base64.b64encode(paths[1].read_bytes()).decode()
            page.evaluate('''async encoded=>{const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));await navigator.clipboard.write([new ClipboardItem({'image/png':new Blob([bytes],{type:'image/png'})})]);}''', payload)
            prose.press('Control+v'); expect(prose.locator('img.document-image')).to_have_count(count + 1); settled(); expect(panel).to_be_visible()
            page.locator('[data-document-image-close]').click(); saved()
            record('Pasting a real PNG from the browser clipboard uploads it and opens its tools immediately')

            # A browser DragEvent carries an actual File and runs the same network
            # upload as an OS drop. Coordinates target the first text paragraph.
            count = len(images()); target = prose.locator('p').first; target.evaluate("element=>element.scrollIntoView({block:'center',behavior:'instant'})")
            box = target.bounding_box(); point = {'x': box['x'] + 8, 'y': box['y'] + 10}
            page.evaluate('''({encoded,x,y})=>{const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));const transfer=new DataTransfer();transfer.items.add(new File([bytes],'dropped.png',{type:'image/png'}));const target=document.elementFromPoint(x,y);if(!target?.closest('.document-prose'))throw new Error('Drop helper target is covered');target.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:transfer,clientX:x,clientY:y}));}''', {'encoded': payload, **point})
            expect(prose.locator('img.document-image')).to_have_count(count + 1); settled(); expect(panel).to_be_visible()
            assert selected_id() == images()[0]['id'], 'The drop should be in the first paragraph, not at the previous caret at the document end'
            page.locator('[data-document-image-close]').click(); saved()
            record('Image drop uses the visible drop position rather than the previous caret and opens the uploaded image tools')

            # Upload history is isolated from typing and settings so an immediate
            # Undo removes the image and Redo recovers it with usable selection.
            prose.press('Control+End'); prose.press('Enter'); count = len(images()); upload([paths[2]])
            inserted_id = selected_id(); expect(panel).to_be_visible()
            page.get_by_role('button', name='Отменить последнее изменение', exact=True).click(); expect(prose.locator('img.document-image')).to_have_count(count)
            page.get_by_role('button', name='Повторить отменённое изменение', exact=True).click(); expect(prose.locator('img.document-image')).to_have_count(count + 1)
            assert any(image['id'] == inserted_id for image in images())
            prose.locator(f'img[data-image-id="{inserted_id}"]').click(); expect(panel).to_be_visible()
            record('Immediate Undo and Redo preserve all earlier images and recover the last insertion with working tools')

            for width in (390, 768, 1440, 390):
                page.set_viewport_size({'width': width, 'height': 900}); expect(panel).to_be_visible(); expect(panel).to_be_in_viewport()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                if width < 1200: assert panel.evaluate('element=>element.matches(":popover-open")')
                else: assert panel.get_attribute('popover') is None
                page.locator('[data-document-image-alt]').fill(f'Изображение на экране {width}'); page.locator('[data-document-image-width]').fill('220'); page.locator('[data-document-image-width]').press('Tab')
                current = next(item for item in images() if item['id'] == inserted_id); assert current['width'] == 220 and current['alt'] == f'Изображение на экране {width}'
            shot('editor-image-tools-mobile.png')
            page.keyboard.press('Escape'); expect(panel).to_be_hidden(); assert page.locator(':popover-open').count() == 0
            prose.locator(f'img[data-image-id="{inserted_id}"]').click(); expect(panel).to_be_visible(); expect(panel).to_be_in_viewport()
            page.locator('[data-document-image-close]').click(); prose.press_sequentially('Мобильное продолжение. '); assert len(images()) == count + 1
            saved(); before = state()['body']; page.reload(); ready(); assert state()['body'] == before
            record('The mobile sheet stays in the viewport, survives responsive resizing, closes and reopens, edits the right image and persists all content after reload')

            # A naturally wide wrapping image must leave useful text space
            # immediately, before the author discovers the width control.
            page.set_viewport_size({'width': 1440, 'height': 1100})
            prose.press('Control+End'); prose.press('Enter'); upload([wide], layout='wrap')
            wide_id = selected_id(); assert wide_id and images()[-1].get('width') is None
            page.locator('[data-document-image-close]').click()
            prose.press_sequentially('Наблюдения рядом с широким изображением поясняют выбранный метод и исследовательский вопрос. ' * 5)
            wide_image = prose.locator(f'img[data-image-id="{wide_id}"]')
            flow = wide_image.evaluate('''image => {
                const prose=image.closest('.document-prose'), style=getComputedStyle(prose), rect=image.getBoundingClientRect();
                const textWidth=prose.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight);
                const walker=document.createTreeWalker(prose,NodeFilter.SHOW_TEXT), tops=new Set();let node;
                while((node=walker.nextNode())) for(let index=0;index<node.length;index++) {
                    if(!node.textContent[index].trim())continue;
                    const range=document.createRange();range.setStart(node,index);range.setEnd(node,index+1);
                    const r=range.getBoundingClientRect();
                    if(r.top>=rect.top-1&&r.bottom<=rect.bottom+1&&(r.right<rect.left||r.left>rect.right))tops.add(Math.round(r.top));
                }
                return {imageWidth:rect.width,textWidth,linesBeside:tops.size};
            }''')
            assert flow['imageWidth'] <= flow['textWidth'] * .45 + 1 and flow['linesBeside'] >= 3, flow
            wide_image.click(); page.locator('[data-document-image-width]').fill('480'); page.locator('[data-document-image-width]').press('Tab')
            assert abs(wide_image.bounding_box()['width']-480)<1
            page.locator('[data-document-image-width]').fill('50'); page.locator('[data-document-image-width]').press('Tab')
            assert not page.locator('[data-document-image-width]').evaluate('input=>input.validity.valid')
            page.locator('[data-document-image-close]').click()
            expect(panel).to_be_visible()
            page.keyboard.press('Escape')
            expect(panel).to_be_hidden()
            assert page.locator('[data-document-image-width]').is_disabled()
            assert page.locator('.document-editor-form').evaluate('form=>form.checkValidity()')
            saved()
            page.get_by_role('button', name='Сохранить черновик', exact=True).click()
            page.wait_for_url(re.compile(r'/research/[^/]+/$'))
            go('/research/'+report['work_id']+'/edit/'); ready()
            current = next(image for image in images() if image['id'] == wide_id)
            assert current['width'] == 480 and current['layout'] == 'wrap'
            record('A wide image wraps several real text lines by default, respects an explicit width and cannot leave a hidden invalid control blocking draft saving', wide_image_flow=flow)

            assert not report['javascript_errors'], report['javascript_errors']
            report['status'] = 'passed'; report['final_images'] = len(images()); save()
        except Exception as error:
            report['status'] = 'failed'; report['failure'] = type(error).__name__ + ': ' + str(error); save()
            try: page.screenshot(path=str(OUT / 'failure.png'), full_page=True)
            except Exception: pass
            raise
        finally:
            browser.close()
    print(json.dumps({'checks': len(report['passed']), 'work_id': report['work_id'], 'javascript_errors': report['javascript_errors']}))


if __name__ == '__main__':
    run()
