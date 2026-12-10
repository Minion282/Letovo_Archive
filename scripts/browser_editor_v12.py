"""Exercise the local rich-document workflow through ordinary browser forms."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18088').rstrip('/')
if urlparse(BASE).hostname not in ('localhost', '127.0.0.1'):
    raise SystemExit('Проверка разрешена только на отдельном локальном экземпляре.')
OUT = ROOT / 'work' / 'document-browser'
SHOTS = ROOT / 'docs' / 'screenshots-v1.2'
PASSWORD = os.environ.get('BROWSER_DEMO_PASSWORD', 'Demo-Archive-2027!')
TITLE = 'Редактор и замечания — ' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
ORIGINAL = 'Первый фрагмент исследования для проверки замечаний.'
SECOND = 'Второй абзац поясняет выбранный метод исследования.'
CORRECTION = 'Исправление после проверки: уточнены результаты.'
NOTES = ['Уточните формулировку исследовательского вопроса.', 'Добавьте пояснение к этому изображению.', 'Свяжите текст с выводом на изображении.']


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    image = OUT / 'inline-research.png'
    Image.new('RGB', (360, 180), (199, 225, 211)).save(image, format='PNG')
    results, errors, dialogs = [], [], []
    with sync_playwright() as p:
        options = {'headless': True, 'args': ['--no-sandbox']}
        executable = os.environ.get('CHROMIUM_PATH', '/usr/bin/chromium')
        if Path(executable).exists(): options['executable_path'] = executable
        browser = p.chromium.launch(**options)
        contexts = {role: browser.new_context(viewport={'width':1440, 'height':1100}) for role in ['student','moderator','guest']}
        pages = {role: context.new_page() for role, context in contexts.items()}
        for page in pages.values():
            page.set_default_timeout(15000)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: (dialogs.append(dialog.type), dialog.accept()))
        student, moderator, guest = (pages[key] for key in ['student','moderator','guest'])

        def go(page, path):
            response = page.goto(BASE + path)
            assert response.status == 200, (path, response.status)

        def login(page, role):
            go(page, '/accounts/login/')
            page.locator('#id_username').fill(role + '@example.test')
            page.locator('#id_password').fill(PASSWORD)
            page.locator('main button[type=submit]').click()
            go(page, '/accounts/divisions/')
            selector = page.locator('#id_division')
            if selector.count():
                options = selector.locator('option').evaluate_all('(nodes)=>nodes.filter(n=>n.value).map(n=>({value:n.value,label:n.textContent}))')
                assert options, 'No division available for demo role'
                selected = next((item for item in options if item['value']=='1' or 'гуманитар' in item['label'].lower()), options[0])
                selector.select_option(selected['value'])
                page.get_by_role('button', name='Открыть раздел', exact=True).click()

        def ready(page):
            try:
                page.wait_for_function('Boolean(document.querySelector("[data-document-widget]")?.documentEditor?.editor)')
            except Exception:
                print('Editor unavailable at', page.url, page.locator('body').inner_text()[:6000], flush=True)
                page.screenshot(path=str(OUT/'failure.png'), full_page=True)
                raise
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').inner_text()

        def editor_state(page):
            return page.locator('[data-document-widget]').evaluate('(root)=>root.documentEditor.getState()')

        def save_draft(page):
            page.get_by_role('button', name='Сохранить черновик', exact=True).click()
            assert page.locator('.errorlist').count()==0, page.locator('.errorlist').all_text_contents()

        def select_fragment(page, kind):
            if kind=='image':
                page.locator('.document-prose img.document-image').first.click()
            else:
                page.locator('.document-prose').evaluate('''(element,kind)=>{
                    const walker=document.createTreeWalker(element,NodeFilter.SHOW_TEXT);
                    let text=walker.nextNode(); while(text&&!text.textContent.trim()) text=walker.nextNode();
                    const range=document.createRange(); range.setStart(text,0);
                    if(kind==='mixed') range.setEndAfter(element.querySelector('img'));
                    else range.setEnd(text,Math.min(18,text.textContent.length));
                    const selection=window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
                    document.dispatchEvent(new Event('selectionchange'));
                }''',kind)
            expect(page.locator('[data-document-add-comment]')).to_be_enabled()

        def add_comment(page, kind, text, count):
            select_fragment(page,kind)
            page.locator('[data-document-add-comment]').click()
            page.locator('[data-document-comment-input]').fill(text)
            page.locator('[data-document-comment-save]').click()
            expect(page.locator('[data-comment-card]')).to_have_count(count)

        def resolve_all(page):
            while page.locator('[data-comment-card] input[type=checkbox]').count():
                card = page.locator('[data-comment-card]').filter(has=page.locator('input[type=checkbox]')).first
                identifier = card.get_attribute('data-comment-card')
                stable_card = page.locator('[data-comment-card="' + identifier + '"]')
                stable_card.locator('input[type=checkbox]').click()
                expect(stable_card).to_have_count(0)
            state=editor_state(page)
            assert len(state['comments'])==3 and all(note['resolved'] for note in state['comments'])
            assert page.locator('.document-prose [data-comment-id]').count()==0
            assert page.locator('.document-prose img.document-image').evaluate_all('(nodes)=>nodes.every(n=>!n.dataset.commentIds)')

        login(student,'student')
        go(student,'/research/new/')
        ready(student)
        student.locator('#id_title').fill(TITLE)
        student.locator('#id_abstract').fill('Вымышленный документ для браузерной приёмки встроенного редактора, изображений и замечаний.')
        student.locator('#id_keywords').fill('документ, проверка, редактор')
        category=student.locator('#id_section option').evaluate_all('(nodes)=>nodes.filter(n=>n.value).map(n=>n.value)')
        assert category, 'Demo division must contain a category'
        student.locator('#id_section').select_option(category[0])
        content=student.locator('.document-prose')
        content.click()
        content.press_sequentially(ORIGINAL)
        content.press('Enter')
        content.press_sequentially(SECOND)
        student.locator('[data-document-widget]').evaluate('(root)=>root.documentEditor.editor.commands.setTextSelection({from:1,to:16})')
        student.get_by_role('button',name='Жирный',exact=True).click()
        assert student.locator('.document-prose strong').count()>0
        student.get_by_role('button',name='Подготовить документ и добавить изображения',exact=True).click()
        ready(student)
        work_id=student.url.rstrip('/').split('/')[-2]
        work_path='/research/'+work_id+'/'
        student.locator('[data-document-widget]').evaluate('(root)=>root.documentEditor.editor.commands.focus("end")')
        student.locator('[data-document-image-input]').set_input_files(str(image))
        expect(student.locator('.document-prose img.document-image')).to_have_count(1)
        student.wait_for_function('!document.querySelector("[data-document-status]").textContent.includes("Загрузка")')
        upload_id=editor_state(student)['body']['content'][-1]['content'][-1]['attrs']['id']
        student.evaluate('window.scrollTo(0,0)')
        student.screenshot(path=str(SHOTS/'editor-author-desktop.png'),full_page=True)
        save_draft(student)
        go(student,work_path+'submit/')
        student.locator('#id_confirm').check()
        student.locator('main button[type=submit]').click()
        assert student.locator('.errorlist').count()==0,student.locator('.errorlist').all_text_contents()
        results.append('Author created formatted document, uploaded inline PNG, saved and submitted without attachment')

        login(moderator,'moderator')
        go(moderator,work_path+'decision/')
        ready(moderator)
        assert moderator.locator('.document-prose').get_attribute('contenteditable')=='false'
        add_comment(moderator,'text',NOTES[0],1)
        add_comment(moderator,'image',NOTES[1],2)
        add_comment(moderator,'mixed',NOTES[2],3)
        state=editor_state(moderator)
        assert len(state['comments'])==3
        assert any(node.get('marks') for node in state['body']['content'][0]['content'] if node['type']=='text')
        moderator.evaluate('window.scrollTo(0,0)')
        moderator.screenshot(path=str(SHOTS/'editor-review-desktop.png'),full_page=True)
        moderator.set_viewport_size({'width':390,'height':844})
        moderator.evaluate('window.scrollTo(0,0)')
        assert moderator.evaluate('document.documentElement.scrollWidth<=innerWidth')
        moderator.screenshot(path=str(SHOTS/'editor-review-mobile.png'),full_page=True)
        moderator.set_viewport_size({'width':1440,'height':1100})
        moderator.locator('#id_action').select_option('CHANGES_REQUESTED')
        moderator.locator('#id_comment').fill('Исправьте выделенные места и поясните изображение. Все сведения учебные.')
        moderator.locator('#id_confirm').check()
        moderator.get_by_role('button',name='Сохранить подтверждённое решение',exact=True).click()
        assert moderator.locator('.errorlist').count()==0,moderator.locator('.errorlist').all_text_contents()
        results.append('Moderator read-only text, image and mixed selections produced three anchored comments plus general return reason')

        go(student,work_path)
        readonly=student.locator('[data-document-readonly]').first
        expect(readonly.locator('[data-readonly-comment-card]')).to_have_count(3)
        readonly.locator('[data-readonly-comment]').first.click()
        assert readonly.locator('.document-active-anchor').count()>0
        go(student,work_path+'edit/')
        ready(student)
        expect(student.locator('[data-comment-card]')).to_have_count(3)
        student.locator('[data-document-widget]').evaluate('(root)=>root.documentEditor.editor.commands.focus("end")')
        student.locator('.document-prose').press('Enter')
        student.locator('.document-prose').press_sequentially(CORRECTION)
        resolve_all(student)
        save_draft(student)
        go(student,work_path+'edit/')
        ready(student)
        assert CORRECTION in student.locator('.document-prose').inner_text()
        assert not student.locator('[data-comment-card]').count()
        assert all(note['resolved'] for note in editor_state(student)['comments'])
        results.append('Received document has read-only anchored sidebar; author edited, resolved all three and persisted marks removal')

        go(student,work_path)
        student.locator('main details.history-item').first.locator('summary').click()
        student.get_by_role('link',name='Восстановить проверенную копию',exact=True).first.click()
        student.locator('#id_confirm').check()
        student.get_by_role('button',name='Восстановить текст и замечания',exact=True).click()
        ready(student)
        expect(student.locator('[data-comment-card]')).to_have_count(3)
        assert CORRECTION not in student.locator('.document-prose').inner_text()
        assert ORIGINAL in student.locator('.document-prose').inner_text()
        assert not any(note['resolved'] for note in editor_state(student)['comments'])
        student.evaluate('window.scrollTo(0,0)')
        student.screenshot(path=str(SHOTS/'editor-restored-review.png'),full_page=True)
        resolve_all(student)
        save_draft(student)
        go(student,work_path+'submit/')
        student.locator('#id_confirm').check()
        student.locator('main button[type=submit]').click()
        assert student.locator('.errorlist').count()==0
        results.append('Restored immutable reviewed copy; original text and all three unresolved comments returned, then resubmitted')

        go(moderator,work_path+'decision/')
        ready(moderator)
        moderator.locator('#id_action').select_option('APPROVED')
        moderator.locator('#id_confirm').check()
        moderator.get_by_role('button',name='Сохранить подтверждённое решение',exact=True).click()
        assert moderator.locator('.errorlist').count()==0,moderator.locator('.errorlist').all_text_contents()
        go(guest,'/research/public/'+work_id+'/')
        expect(guest.get_by_role('heading',name=TITLE,exact=True)).to_be_visible()
        html=guest.content()
        assert ORIGINAL in guest.locator('[data-document-readonly-content]').inner_text()
        assert all(note not in html for note in NOTES)
        assert guest.locator('[data-readonly-comment-card]').count()==0
        assert guest.locator('[data-comment-id]').count()==0
        image_url=guest.locator('[data-document-readonly-content] img').first.get_attribute('src')
        assert upload_id in image_url
        response=guest.request.get(BASE+image_url)
        assert response.status==200 and response.headers['content-type'] in ('image/png','image/jpeg')
        assert response.headers['x-content-type-options']=='nosniff'
        guest.set_viewport_size({'width':390,'height':844})
        assert guest.evaluate('document.documentElement.scrollWidth<=innerWidth')
        guest.screenshot(path=str(SHOTS/'editor-public-mobile.png'),full_page=True)
        results.append('Second version approved; guest reads rich body and inline image without comments or private data; mobile has no overflow')
        assert not errors, errors
        report={'work_id':work_id,'title':TITLE,'passed':results,'javascript_errors':errors,'dialogs':dialogs}
        (OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        for item in results: print('PASS',item,flush=True)
        browser.close()

if __name__=='__main__':
    run()
