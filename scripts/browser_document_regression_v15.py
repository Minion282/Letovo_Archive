"""Compare actual document geometry across the complete local publication flow.

Uses ordinary forms, keyboard typing, image upload and a physical mouse selection.
DOM evaluation only measures geometry or reads state; it never changes the body.
"""
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18107').rstrip('/')
OUT = ROOT / 'work' / 'document-regression-v15'
SHOTS = OUT / 'screenshots'
PASSWORD = 'Demo-Archive-2027!'
TITLE = 'Регрессия документа V1.5 — ' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
PARAGRAPHS = [
    'Первый абзац исследует школьное пространство и способы обсуждения результатов. ' * 5,
    'Второй абзац продолжает описание наблюдений и сопоставляет несколько учебных примеров. ' * 3,
    'Третий абзац объясняет ограничения исследования и предлагает проверяемый вывод. ' * 5,
]
if urlparse(BASE).hostname not in ('localhost', '127.0.0.1'):
    raise SystemExit('Запускайте только на отдельном локальном демонстрационном экземпляре.')


def run():
    OUT.mkdir(parents=True, exist_ok=True); SHOTS.mkdir(parents=True, exist_ok=True)
    image = OUT / 'layout-wrap-fixture.png'
    Image.new('RGB', (160, 320), (179, 211, 194)).save(image, 'PNG')
    measurements, checks, errors = [], [], []
    with sync_playwright() as engine:
        options = {'headless': True, 'args': ['--no-sandbox']}
        executable = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        if executable: options['executable_path'] = executable
        browser = engine.chromium.launch(**options)
        contexts = {role: browser.new_context(viewport={'width':1440, 'height':1100}) for role in ['student','moderator','guest']}
        pages = {role:context.new_page() for role,context in contexts.items()}
        for page in pages.values():
            page.set_default_timeout(20000)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: dialog.accept())
        student, moderator, guest = [pages[role] for role in ['student','moderator','guest']]
        cdp_sessions = {page:page.context.new_cdp_session(page) for page in pages.values()}

        def go(page, path):
            response = page.goto(BASE + path)
            assert response and response.status == 200, (path,response.status if response else None)

        def login(page, role):
            go(page, '/accounts/login/')
            page.locator('#id_username').fill(role+'@example.test')
            page.locator('#id_password').fill(PASSWORD)
            page.locator('main button[type=submit]').click()
            go(page, '/accounts/divisions/')
            select = page.locator('#id_division')
            if select.count():
                choices = select.locator('option').evaluate_all('(options)=>options.filter(option=>option.value).map(option=>({id:option.value,name:option.textContent}))')
                chosen = next((item for item in choices if 'гуманитар' in item['name'].lower()), choices[0])
                select.select_option(chosen['id'])
                page.get_by_role('button', name='Открыть раздел', exact=True).click()

        def ready(page):
            page.wait_for_function('Boolean(document.querySelector("[data-document-widget]")?.documentEditor?.editor)')
            page.evaluate('document.fonts.ready')
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').inner_text()

        def geometry(page, label, target=None):
            page.evaluate('document.fonts.ready')
            if target is None:
                target = page.locator('[data-document-widget] .document-prose') if page.locator('[data-document-widget]').count() else page.locator('[data-document-readonly-content]').first
            data = target.evaluate('''element => {
                const editable = element.classList.contains('document-prose');
                const paper = editable ? element.closest('[data-document-surface]') : element;
                const root = editable ? element : element.firstElementChild;
                const style = getComputedStyle(element);
                const paperStyle = getComputedStyle(paper);
                const rect = paper.getBoundingClientRect();
                const rootRect = root.getBoundingClientRect();
                const textWidth = editable ? rootRect.width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) : rootRect.width;
                return {paper:rect.width,text:textWidth,paddingLeft:editable?parseFloat(style.paddingLeft):parseFloat(paperStyle.paddingLeft),paddingRight:editable?parseFloat(style.paddingRight):parseFloat(paperStyle.paddingRight),font:getComputedStyle(root).fontFamily,fontSize:getComputedStyle(root).fontSize,lineHeight:getComputedStyle(root).lineHeight,viewport:innerWidth};
            }''')
            data['view'] = label; measurements.append(data)
            # Chromium's DOM snapshot contains the resolved marker glyphs. DOM
            # list nesting alone missed a responsive built-in-counter bug.
            snapshot = cdp_sessions[page].send('DOMSnapshot.captureSnapshot', {'computedStyles':[]})
            document, strings = snapshot['documents'][0], snapshot['strings']
            nodes, layout = document['nodes'], document['layout']
            pseudo = nodes.get('pseudoType', {'index':[], 'value':[]})
            marker_nodes = {index for index,value in zip(pseudo['index'], pseudo['value']) if strings[value] == 'marker'}
            markers = [strings[layout['text'][index]].strip().rstrip('.') for index,node in enumerate(layout['nodeIndex']) if node in marker_nodes]
            markers = [text for text in markers if re.fullmatch(r'\d+(?:\.\d+)*', text)]
            expected_markers = ['1','1.1','1.2','3','3.1','3.2']
            assert markers and len(markers) % len(expected_markers) == 0, (label, markers)
            assert all(markers[index:index+6] == expected_markers for index in range(0,len(markers),6)), (label, markers)
            data['markers'] = markers
            ordered = target.locator('ol[start="3"]')
            expect(ordered.first).to_have_count(1)
            expected_paper = 760 if data['viewport'] == 1440 else 350
            expected_text = 660 if data['viewport'] == 1440 else 308
            assert abs(data['paper']-expected_paper)<1, data
            assert abs(data['text']-expected_text)<1, data
            assert data['fontSize']=='14px' and data['lineHeight']=='21px', data
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), label
            return data

        def both_widths(page, label, target=None):
            page.set_viewport_size({'width':1440,'height':1100}); geometry(page,label+' desktop',target)
            page.set_viewport_size({'width':390,'height':844}); geometry(page,label+' mobile',target)
            page.set_viewport_size({'width':1440,'height':1100})

        def save(page):
            page.get_by_role('button', name='Сохранить черновик', exact=True).click()
            assert not page.locator('.errorlist').count(), page.locator('.errorlist').all_text_contents()

        def screenshot(page, name):
            page.evaluate('document.fonts.ready')
            page.evaluate('window.scrollTo(0, 0)')
            page.screenshot(path=str(SHOTS/name), full_page=True, animations='disabled')

        login(student,'student'); login(moderator,'moderator')
        go(student, '/research/new/'); ready(student)
        student.locator('#id_title').fill(TITLE)
        student.locator('#id_abstract').fill('Вымышленная работа для проверки одинакового отображения документа во всех кабинетах.')
        student.locator('#id_keywords').fill('ширина, документ, проверка')
        categories = student.locator('#id_section option').evaluate_all('(options)=>options.filter(option=>option.value).map(option=>option.value)')
        student.locator('#id_section').select_option(categories[0])
        content = student.locator('.document-prose')
        content.click()
        for index,text in enumerate(PARAGRAPHS):
            if index: content.press('Enter')
            content.press_sequentially(text)
        content.press('Enter')
        student.locator('[data-document-format]').select_option('blockquote')
        content.press_sequentially('Цитата для проверки совместного выделения текста и иллюстрации.')
        content.press('Enter'); content.press('Enter')
        content.press_sequentially('Первый пункт исследования')
        student.get_by_role('button', name='Нумерация', exact=True).click()
        content.press('Enter'); content.press_sequentially('Вложенный пункт один')
        student.get_by_role('button', name='Больше отступ', exact=True).click()
        content.press('Enter'); content.press_sequentially('Вложенный пункт два')
        for _ in range(3): content.press('Enter')
        content.press_sequentially('3. ')
        content.press_sequentially('Самостоятельный список с третьего пункта')
        content.press('Enter'); content.press_sequentially('Вложенный третий один')
        student.get_by_role('button', name='Больше отступ', exact=True).click()
        content.press('Enter'); content.press_sequentially('Вложенный третий два')
        content.press('Control+Home')
        student.get_by_role('button', name='Изображение', exact=True).click()
        student.locator('[data-document-insert-layout]').select_option('wrap')
        student.locator('[data-document-insert-side]').select_option('left')
        student.locator('[data-document-image-input]').set_input_files(str(image))
        expect(student.locator('.document-prose img.document-image')).to_have_count(1)
        close_image = student.locator('[data-document-image-close]')
        if close_image.count() and close_image.is_visible(): close_image.click()
        ready(student)
        both_widths(student,'author editor')
        screenshot(student,'layout-01-author-paper.png')
        save(student)
        work_id = re.search(r'/research/([0-9a-f-]{36})/', student.url).group(1)
        work_path = '/research/'+work_id+'/'
        both_widths(student,'private draft detail')
        go(student,work_path+'submit/'); both_widths(student,'submission preview')
        student.locator('#id_confirm').check()
        student.get_by_role('button',name='Подтвердить отправку',exact=True).click()
        assert not student.locator('.errorlist').count()
        go(moderator,work_path+'decision/'); ready(moderator)
        both_widths(moderator,'moderator review before annotation')
        expect(moderator.locator('#id_review_title')).to_have_value(TITLE)
        assert moderator.locator('#id_review_title').bounding_box()['width']==moderator.locator('#id_review_topic').bounding_box()['width']

        # Read glyph geometry to place a real mouse drag over lines two and three.
        paragraph = moderator.locator('.document-prose > p').first
        paragraph.scroll_into_view_if_needed()
        glyph_lines = paragraph.evaluate('''paragraph => {
            const walker=document.createTreeWalker(paragraph,NodeFilter.SHOW_TEXT);
            let text; while((text=walker.nextNode())&&!text.textContent.trim()){}
            const groups=[];
            for(let index=0;index<text.length;index++){
                const range=document.createRange();range.setStart(text,index);range.setEnd(text,index+1);
                const rect=range.getBoundingClientRect();if(!rect.width)continue;
                let line=groups.find(group=>Math.abs(group.top-rect.top)<1);
                if(!line){line={top:rect.top,height:rect.height,chars:[]};groups.push(line);}
                line.chars.push({left:rect.left,right:rect.right,index});
            }
            return groups;
        }''')
        assert len(glyph_lines)>=3, glyph_lines
        first, last = glyph_lines[1]['chars'][1], glyph_lines[2]['chars'][-2]
        expected_selection = paragraph.evaluate('(paragraph, offsets) => paragraph.textContent.slice(offsets[0], offsets[1])', [first['index'], last['index'] + 1])
        moderator.mouse.move(first['left']+.5,glyph_lines[1]['top']+glyph_lines[1]['height']/2)
        moderator.mouse.down()
        moderator.mouse.move(last['right']-.5,glyph_lines[2]['top']+glyph_lines[2]['height']/2,steps=14)
        moderator.mouse.up()
        expect(moderator.locator('[data-document-add-comment]')).to_be_enabled()
        # The review widget transfers the native range into its pending
        # decoration. Reading getSelection() after selectionchange can therefore
        # legitimately return no ranges; inspect the visible persisted highlight.
        decorations = moderator.locator('.document-selection-range')
        expect(decorations.first).to_be_visible()
        actual_selection = ''.join(decorations.all_text_contents())
        assert actual_selection == expected_selection, {'expected':expected_selection, 'actual':actual_selection, 'first':first, 'last':last}
        metrics = decorations.evaluate_all('elements=>elements.map(element=>({padding:getComputedStyle(element).paddingTop,rects:Array.from(element.getClientRects()).map(rect=>({top:rect.top,bottom:rect.bottom}))}))')
        assert all(item['padding']=='0px' for item in metrics), metrics
        assert min(rect['top'] for item in metrics for rect in item['rects'])>=glyph_lines[1]['top']-1, metrics
        screenshot(moderator,'layout-02-native-two-line-selection.png')
        moderator.locator('[data-document-add-comment]').click()
        moderator.locator('[data-document-comment-input]').fill('Проверьте выделенные две строки и уточните метод исследования.')
        moderator.locator('[data-document-comment-save]').click()
        original_body = moderator.locator('[data-document-widget]').evaluate('root=>root.documentEditor.getState().body')
        content_review = moderator.locator('.document-prose')
        content_review.click(); content_review.press('Control+a')
        expect(content_review.locator('img.document-pending-image')).to_have_count(1)
        expect(content_review.locator('blockquote .document-selection-range').first).to_be_visible()
        moderator.locator('[data-document-add-comment]').click()
        moderator.locator('[data-document-comment-input]').fill('Проверка общего выделения текста, цитаты и картинки.')
        expect(content_review.locator('img.document-pending-image')).to_have_count(1)
        expect(content_review.locator('blockquote .document-selection-range').first).to_be_visible()
        assert moderator.locator('[data-document-widget]').evaluate('root=>root.documentEditor.getState().body') == original_body
        moderator.locator('[data-document-comment-cancel]').click()
        content_review.press('Control+End'); content_review.press('Shift+ArrowLeft')
        expect(content_review.locator('.document-selection-range').first).to_be_visible()
        expect(moderator.locator('[data-document-add-comment]')).to_be_enabled()
        both_widths(moderator,'moderator review with comment')
        screenshot(moderator,'layout-03-review-same-paper.png')
        moderator.locator('#id_action').select_option('CHANGES_REQUESTED')
        moderator.locator('#id_comment').fill('Учебное замечание к выбранным строкам.')
        moderator.locator('#id_confirm').check()
        moderator.get_by_role('button',name='Сохранить подтверждённое решение',exact=True).click()
        assert not moderator.locator('.errorlist').count(),moderator.locator('.errorlist').all_text_contents()
        go(student,work_path); both_widths(student,'returned private detail')
        expect(student.locator('#remaining-review-comments')).to_contain_text('осталось 1')
        expect(student.locator('.primary-actions button')).to_be_disabled()
        student.locator('details.history-item').first.locator('summary').click()
        reviewed = student.locator('.reviewed-copy [data-document-readonly-content]').first
        both_widths(student,'immutable reviewed history',reviewed)
        go(student,work_path+'submit/'); both_widths(student,'blocked resubmission preview')
        expect(student.get_by_role('button',name='Подтвердить отправку',exact=True)).to_be_disabled()
        go(student,work_path+'edit/'); ready(student); both_widths(student,'revision editor with comment')
        student.locator('[data-comment-card] input[type=checkbox]').first.click()
        expect(student.locator('[data-comment-card]')).to_have_count(0)
        save(student)
        go(student,work_path+'submit/'); both_widths(student,'resolved resubmission preview')
        student.locator('#id_confirm').check();student.get_by_role('button',name='Подтвердить отправку',exact=True).click()
        go(moderator,work_path+'decision/'); ready(moderator)
        moderator.locator('#id_action').select_option('APPROVED');moderator.locator('#id_confirm').check()
        moderator.get_by_role('button',name='Сохранить подтверждённое решение',exact=True).click()
        assert not moderator.locator('.errorlist').count()
        go(guest,'/research/public/'+work_id+'/');both_widths(guest,'public published document')
        assert not guest.locator('[data-readonly-comment-card]').count()
        screenshot(guest,'layout-04-public-same-paper.png')
        guest.set_viewport_size({'width':390,'height':844}); screenshot(guest,'layout-05-public-mobile-paper.png')
        assert not errors, errors
        checks.extend(['760px paper / 660px text in every desktop view','350px paper / 308px text at 390px in every view','Native two-line mouse selection has no upper-line blue background','Keyboard selection includes text, image and quote; composer focus preserves selection and JSON','Fragment counter disables resubmission until resolution','Public rendering omits comments; immutable history retains reviewed copy'])
        report={'base':BASE,'work_id':work_id,'title':TITLE,'checks':checks,'geometry':measurements,'browser_errors':errors}
        (OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        browser.close()
    print(json.dumps({'checks':len(checks),'geometry_measurements':len(measurements),'browser_errors':errors,'work_id':work_id},ensure_ascii=False),flush=True)


if __name__=='__main__':
    run()
