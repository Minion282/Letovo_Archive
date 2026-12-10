"""Browser checks for real text flow, list nesting and exact review selection.

Use only a separate local demo instance. Creates fictional research through normal
forms; DOM ranges and editor selection APIs choose the same positions a user can.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18097').rstrip('/')
if urlparse(BASE).hostname not in ('localhost', '127.0.0.1'):
    raise SystemExit('Use an isolated local demo instance for browser checks.')
OUT = ROOT / 'work' / 'browser-editor-v14'
SHOTS = ROOT / 'docs' / 'screenshots-v1.4'
TITLE = 'Обтекание и списки 1.4 — ' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
PASSWORD = os.environ.get('BROWSER_DEMO_PASSWORD', 'Demo-Archive-2027!')
TOP = 'Текст над иллюстрацией.'
PARA_A = 'Первый абзац рядом с изображением раскрывает предмет исследования, основные понятия и выбранный подход. '
PARA_B = 'Второй абзац продолжает пояснение рядом с иллюстрацией. Здесь удобно сопоставлять изображение и результаты наблюдений. '
EXACT = 'Для точной проверки выделения ' + ('сопоставим наблюдения, выводы и подтверждающие данные исследования. ' * 7)
ITEMS = ['Пункт Альфа', 'Пункт Бета', 'Пункт Гамма']
NOTE = 'Проверьте только две выделенные строки.'


def run():
    from PIL import Image
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    png = OUT / 'square.png'
    Image.new('RGB', (360, 360), (197, 221, 207)).save(png)
    report = {'title': TITLE, 'passed': [], 'javascript_errors': []}

    def record(message, **data):
        report['passed'].append(message)
        report.update(data)
        (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print('PASS', message, flush=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH', '/usr/bin/chromium'), headless=True, args=['--no-sandbox'])
        contexts = {name: browser.new_context(viewport={'width': 1440, 'height': 1100}) for name in ('student', 'moderator')}
        pages = {name: ctx.new_page() for name, ctx in contexts.items()}
        for page in pages.values():
            page.set_default_timeout(20000)
            page.on('pageerror', lambda error: report['javascript_errors'].append(str(error)))
            page.on('dialog', lambda dialog: dialog.accept())
        student, moderator = pages['student'], pages['moderator']

        def go(page, path):
            response = page.goto(BASE + path)
            assert response and response.status == 200, (path, response.status if response else None)

        def login(page, role):
            go(page, '/accounts/login/')
            page.locator('#id_username').fill(role + '@example.test')
            page.locator('#id_password').fill(PASSWORD)
            page.locator('main button[type=submit]').click()
            go(page, '/accounts/divisions/')
            if page.locator('#id_division').count():
                page.locator('#id_division').select_option('1')
                page.get_by_role('button', name='Открыть раздел', exact=True).click()

        def ready(page):
            page.wait_for_function('Boolean(document.querySelector("[data-document-widget]")?.documentEditor?.editor)')
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').inner_text()

        def state(page):
            return page.locator('[data-document-widget]').evaluate('(root)=>root.documentEditor.getState()')

        def saved(page):
            page.wait_for_function('document.querySelector("[data-document-status]")?.textContent.includes("Сохранено автоматически")', timeout=25000)
            assert not page.locator('[data-document-error]').is_visible(), page.locator('[data-document-error]').inner_text()

        def select_text(page, text, length=0):
            page.locator('[data-document-widget]').evaluate('''(root,{text,length})=>{
              const editor=root.documentEditor.editor; let start=null;
              editor.state.doc.descendants((node,pos)=>{if(start===null&&node.isText&&node.text.includes(text))start=pos+node.text.indexOf(text)});
              if(start===null)throw new Error('Text absent: '+text);
              editor.chain().focus().setTextSelection({from:start,to:start+length}).run();
            }''', {'text': text, 'length': length})

        def list_paths(body):
            paths = {}
            def visit(node, path):
                if node['type'] == 'orderedList':
                    start = node.get('attrs', {}).get('start', 1)
                    for index, child in enumerate(node.get('content', [])):
                        visit(child, path + [start + index])
                    return
                if node['type'] == 'text' and node.get('text') in ITEMS:
                    paths[node['text']] = path
                for child in node.get('content', []):
                    visit(child, path)
            visit(body, [])
            return paths

        # Real character rectangles prove that several lines and paragraphs flow
        # alongside the image, rather than checking the float property alone.
        flow_geometry = '''(prose,side)=>{
          const image=prose.querySelector('img.document-image'), box=image.getBoundingClientRect();
          const lines=new Set(), paragraphs=new Set(), samples=[];
          [...prose.querySelectorAll('p')].forEach((paragraph,index)=>{
            const walker=document.createTreeWalker(paragraph,NodeFilter.SHOW_TEXT); let text;
            while(text=walker.nextNode())for(let i=0;i<text.length;i++){
              if(!text.textContent[i].trim())continue;
              const range=document.createRange(); range.setStart(text,i);range.setEnd(text,i+1);
              for(const rect of range.getClientRects()){
                const beside=side==='left'?rect.left>=box.right+3:rect.right<=box.left-3;
                if(beside&&rect.top>=box.top-1&&rect.bottom<=box.bottom+1){lines.add(Math.round(rect.top));paragraphs.add(index);if(samples.length<8)samples.push({x:rect.left,y:rect.top})}
              }
            }
          });
          return {side,image:{x:box.x,y:box.y,width:box.width,height:box.height},lineCount:lines.size,paragraphCount:paragraphs.size,samples};
        }'''
        block_geometry = '''prose=>{
          const image=prose.querySelector('img.document-image'),box=image.getBoundingClientRect();
          const walker=document.createTreeWalker(prose,NodeFilter.SHOW_TEXT);let node;let lowest=Infinity;
          while(node=walker.nextNode()){
            if(!(image.compareDocumentPosition(node)&Node.DOCUMENT_POSITION_FOLLOWING)||!node.textContent.trim())continue;
            for(let i=0;i<node.length;i++){
              if(!node.textContent[i].trim())continue;
              const range=document.createRange();range.setStart(node,i);range.setEnd(node,i+1);
              for(const rect of range.getClientRects())lowest=Math.min(lowest,rect.top);
            }
          }
          return {imageBottom:box.bottom,firstFollowingTextTop:lowest,float:getComputedStyle(image).float,display:getComputedStyle(image).display};
        }'''

        try:
            login(student, 'student')
            go(student, '/research/new/')
            ready(student)
            student.locator('#id_title').fill(TITLE)
            student.locator('#id_abstract').fill('Вымышленный материал для проверки обтекания, нумерации и точного выделения.')
            student.locator('#id_keywords').fill('обтекание, нумерация, проверка')
            section = student.locator('#id_section option').evaluate_all('(nodes)=>nodes.find(n=>n.value)?.value')
            student.locator('#id_section').select_option(section)
            prose = student.locator('.document-prose')
            prose.click()
            prose.press_sequentially(TOP)
            prose.press('Enter')
            student.get_by_role('button', name='Изображение', exact=True).click()
            expect(student.locator('[data-document-image-insert-panel]')).to_be_visible()
            labels = student.locator('[data-document-insert-layout] option').all_text_contents()
            assert labels == ['Текст сверху и снизу', 'Обтекание текстом'], labels
            student.locator('[data-document-insert-layout]').select_option('wrap')
            student.locator('[data-document-insert-side]').select_option('left')
            with student.expect_file_chooser() as chooser:
                student.locator('[data-document-image-choose]').click()
            chooser.value.set_files(str(png))
            expect(prose.locator('img.document-image')).to_have_count(1)
            student.wait_for_function('!document.querySelector("[data-document-status]").textContent.includes("Загрузка")')
            work_id = student.url.rstrip('/').split('/')[-2]
            work_path = '/research/' + work_id + '/'
            report['work_id'] = work_id
            prose.locator('img.document-image').click()
            student.locator('[data-document-image-width]').fill('240')
            student.locator('[data-document-image-width]').press('Tab')
            student.locator('[data-document-widget]').evaluate('''root=>{const editor=root.documentEditor.editor;editor.chain().focus('end').run()}''')
            prose.press_sequentially(PARA_A)
            prose.press('Enter')
            prose.press_sequentially(PARA_B)
            prose.press('Enter')
            prose.press_sequentially(EXACT)
            prose.press('Enter')
            for index, text in enumerate(ITEMS):
                if index: prose.press('Enter')
                prose.press_sequentially(text)
            saved(student)
            left = prose.evaluate(flow_geometry, 'left')
            assert left['lineCount'] >= 4 and left['paragraphCount'] >= 2, left
            student.evaluate('window.scrollTo(0,0)')
            student.screenshot(path=str(SHOTS / 'editor-wrap-left.png'), full_page=True)
            record('Wrap-left: four or more real text lines from multiple paragraphs flow alongside the image', wrap_left=left)

            prose.locator('img.document-image').click()
            student.locator('[data-document-image-float]').select_option('right')
            right = prose.evaluate(flow_geometry, 'right')
            assert right['lineCount'] >= 4 and right['paragraphCount'] >= 2, right
            student.locator('[data-document-image-layout]').select_option('block')
            block = prose.evaluate(block_geometry)
            assert block['display'] == 'block' and block['float'] == 'none', block
            assert block['firstFollowingTextTop'] >= block['imageBottom'] - 1, block
            saved(student)
            student.reload()
            ready(student)
            prose = student.locator('.document-prose')
            assert state(student)['body']['content'][1]['content'][0]['attrs']['layout'] == 'block'
            assert prose.evaluate(block_geometry)['float'] == 'none'
            student.evaluate('window.scrollTo(0,0)')
            student.screenshot(path=str(SHOTS / 'editor-block-mode.png'), full_page=True)
            record('Wrap-right also spans paragraphs; block mode puts all following text below the image and survives reload', wrap_right=right, block=block)

            select_text(student, ITEMS[0])
            start = student.locator('[data-document-widget]').evaluate('root=>root.documentEditor.editor.state.selection.from')
            select_text(student, ITEMS[-1], len(ITEMS[-1]))
            end = student.locator('[data-document-widget]').evaluate('root=>root.documentEditor.editor.state.selection.to')
            student.locator('[data-document-widget]').evaluate('(root,{start,end})=>root.documentEditor.editor.commands.setTextSelection({from:start,to:end})', {'start':start,'end':end})
            student.get_by_role('button', name='Нумерация', exact=True).click()
            select_text(student, ITEMS[1])
            student.get_by_role('button', name='Больше отступ', exact=True).click()
            assert list_paths(state(student)['body'])[ITEMS[1]] == [1,1]
            select_text(student, ITEMS[2])
            student.get_by_role('button', name='Больше отступ', exact=True).click()
            assert list_paths(state(student)['body'])[ITEMS[2]] == [1,2]
            select_text(student, ITEMS[1])
            student.get_by_role('button', name='Меньше отступ', exact=True).click()
            paths = list_paths(state(student)['body'])
            assert paths[ITEMS[1]] == [2], paths
            expect(student.get_by_role('button', name='Меньше отступ', exact=True)).to_be_disabled()
            prose.press('Shift+Tab')
            assert list_paths(state(student)['body'])[ITEMS[1]] == [2]
            select_text(student, ITEMS[2])
            student.get_by_role('button', name='Меньше отступ', exact=True).click()
            for text in ITEMS[1:]:
                select_text(student, text)
                student.get_by_role('button', name='Больше отступ', exact=True).click()
            saved(student)
            student.reload()
            ready(student)
            paths = list_paths(state(student)['body'])
            assert paths == {ITEMS[0]:[1],ITEMS[1]:[1,1],ITEMS[2]:[1,2]}, paths
            student.evaluate('window.scrollTo(0,0)')
            student.screenshot(path=str(SHOTS / 'editor-hierarchical-lists.png'), full_page=True)
            record('Single indent produces 1.1/1.2; outdent retains ordered lists; root outdent is disabled; nesting survives reload', list_paths=paths)

            # Keep the image wrapped for the shared desktop paper comparison.
            student.locator('.document-prose img.document-image').click()
            student.locator('[data-document-image-layout]').select_option('wrap')
            student.locator('[data-document-image-float]').select_option('left')
            saved(student)
            editor_geometry = student.locator('.document-surface').evaluate('surface=>{const prose=surface.querySelector(".document-prose"),style=getComputedStyle(prose);return {paper:surface.getBoundingClientRect().width,inner:prose.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)}}')
            assert abs(editor_geometry['paper']-760)<=2 and abs(editor_geometry['inner']-660)<=2,editor_geometry
            go(student, work_path)
            article = student.locator('[data-document-readonly-content]').first
            readonly_geometry = article.evaluate('article=>{const style=getComputedStyle(article);return {paper:article.getBoundingClientRect().width,inner:article.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)}}')
            assert abs(readonly_geometry['paper']-760)<=2 and abs(readonly_geometry['inner']-660)<=2,readonly_geometry
            assert abs(editor_geometry['inner']-readonly_geometry['inner'])<=1
            go(student, work_path+'submit/')
            student.locator('#id_confirm').check()
            student.locator('main button[type=submit]').click()
            assert not student.locator('.errorlist').count(),student.locator('.errorlist').all_text_contents()
            record('Editor and read-only document have the same 760px paper and 660px text measure', editor_geometry=editor_geometry, readonly_geometry=readonly_geometry)

            login(moderator,'moderator')
            go(moderator,work_path+'decision/')
            ready(moderator)
            before = state(moderator)['body']
            exact = moderator.locator('.document-prose p').filter(has_text='Для точной проверки выделения').first
            selection = exact.evaluate('''paragraph=>{
              const walker=document.createTreeWalker(paragraph,NodeFilter.SHOW_TEXT);const chars=[];let node;let offset=0;
              while(node=walker.nextNode())for(let i=0;i<node.length;i++){
                const range=document.createRange();range.setStart(node,i);range.setEnd(node,i+1);
                const rect=range.getBoundingClientRect();
                chars.push({node,index:i,offset:offset++,top:Math.round(rect.top),bottom:rect.bottom,text:node.textContent[i]});
              }
              const tops=[...new Set(chars.filter(c=>c.text.trim()).map(c=>c.top))];
              if(tops.length<3)throw new Error('Need at least three wrapped lines');
              const wanted=tops.slice(-2);const selected=chars.filter(c=>wanted.includes(c.top));
              const first=selected[0],last=selected[selected.length-1];
              const range=document.createRange();range.setStart(first.node,first.index);range.setEnd(last.node,last.index+1);
              const expected=range.toString();const native=window.getSelection();native.removeAllRanges();native.addRange(range);
              document.dispatchEvent(new Event('selectionchange'));
              return {expected,selectedTops:wanted,upperTop:tops[tops.length-3],firstOffset:first.offset,lastOffset:last.offset+1};
            }''')
            expect(moderator.locator('[data-document-add-comment]')).to_be_enabled()
            pending = exact.locator('.document-selection-range')
            assert ''.join(pending.all_text_contents()) == selection['expected']
            bounds = pending.evaluate_all('(elements)=>elements.flatMap(e=>[...e.getClientRects()].map(r=>({top:r.top,bottom:r.bottom})))')
            assert bounds and min(rect['top'] for rect in bounds) >= min(selection['selectedTops'])-1, (selection,bounds)
            assert state(moderator)['body'] == before
            moderator.locator('[data-document-add-comment]').click()
            moderator.locator('[data-document-comment-input]').fill(NOTE)
            assert ''.join(exact.locator('.document-selection-range').all_text_contents()) == selection['expected']
            assert state(moderator)['body'] == before
            moderator.evaluate('window.scrollTo(0,0)')
            moderator.screenshot(path=str(SHOTS/'editor-exact-two-lines.png'),full_page=True)
            moderator.locator('[data-document-comment-save]').click()
            assert ''.join(exact.locator('[data-comment-id]').all_text_contents()) == selection['expected']
            after=state(moderator)['body']
            def strip_comments(node):
                result={key:value for key,value in node.items() if key not in ('marks','content')}
                marks=[mark for mark in node.get('marks',[]) if mark['type']!='comment']
                if marks:result['marks']=marks
                if 'attrs' in result and 'commentIds' in result['attrs']:
                    result['attrs']={key:value for key,value in result['attrs'].items() if key!='commentIds'}
                if 'content' in node:
                    children=[]
                    for child in node['content']:
                        child=strip_comments(child)
                        if children and child['type']=='text' and children[-1]['type']=='text' and child.get('marks',[])==children[-1].get('marks',[]):
                            children[-1]['text']+=child['text']
                        else:children.append(child)
                    result['content']=children
                return result
            assert strip_comments(after)==strip_comments(before)
            moderator.set_viewport_size({'width':390,'height':844})
            assert moderator.evaluate('document.documentElement.scrollWidth<=innerWidth')
            moderator.evaluate('window.scrollTo(0,0)')
            moderator.screenshot(path=str(SHOTS/'editor-selection-mobile.png'),full_page=True)
            record('Exactly two lower wrapped lines are highlighted through composer focus, without touching the upper line or document body', exact_selection=selection, selection_rects=bounds)
            assert report['javascript_errors']==[],report['javascript_errors']
            report['success']=True
            (OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        except Exception:
            report['success']=False
            for name,page in pages.items():
                try:page.screenshot(path=str(OUT/f'failure-{name}.png'),full_page=True)
                except Exception:pass
            (OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            raise
        finally:
            browser.close()


if __name__=='__main__':
    run()
