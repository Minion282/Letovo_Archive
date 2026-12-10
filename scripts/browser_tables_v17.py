from pathlib import Path
from playwright.sync_api import sync_playwright
import json
BASE='http://127.0.0.1:18128'
OUT=Path('work/tables-v17');OUT.mkdir(exist_ok=True)
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox'])
 page=browser.new_page(viewport={'width':1540,'height':1100});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto(BASE+'/accounts/login/');page.locator('#id_username').fill('student@example.test');page.locator('#id_password').fill('Demo-Archive-2027!');page.locator('main button[type=submit]').click();page.goto(BASE+'/accounts/divisions/')
 if page.locator('#id_division').count():
  page.locator('#id_division').select_option(label='Социально-гуманитарные исследования');page.get_by_role('button',name='Открыть раздел',exact=True).click()
 page.goto(BASE+'/research/new/');page.wait_for_function('Boolean(document.querySelector("[data-document-widget]")?.documentEditor?.editor)')
 E='document.querySelector("[data-document-widget]").documentEditor.editor'
 page.locator('.document-prose').click();page.get_by_role('button',name='Таблица',exact=True).click()
 assert page.locator('.document-prose table').count()==1
 assert page.locator('[data-document-table-inspector]').is_visible()
 page.locator('[data-table-rows]').fill('4');page.locator('[data-table-columns]').fill('4');page.locator('[data-table-resize]').click()
 assert page.locator('.document-prose tr').count()==4
 assert page.locator('.document-prose tr').first.locator('td,th').count()==4
 # Type into a real cell, then resize the table without losing it.
 page.locator('.document-prose tr').first.locator('th,td').first.click();page.keyboard.type('Сохраняемый текст')
 page.locator('input[data-table-width]').fill('70');page.locator('input[data-table-width]').press('Tab');page.locator('[data-table-alignment]').select_option('center')
 page.locator('[data-table-column="0"]').fill('240');page.locator('[data-table-column="0"]').press('Tab')
 assert 'Сохраняемый текст' in page.locator('.document-prose table').text_content()
 page.locator('[data-table-rows]').fill('5');page.locator('[data-table-columns]').fill('5');page.locator('[data-table-resize]').click()
 assert 'Сохраняемый текст' in page.locator('.document-prose table').text_content()
 page.screenshot(path=str(OUT/'before-shrink.png'),full_page=True)
 # Destructive shrink requires a concrete browser confirmation and cancel keeps data.
 target=page.locator('.document-prose tr').last.locator('td,th').last
 target.evaluate('(e)=>e.scrollIntoView({block:"center",behavior:"instant"})');target.click();page.keyboard.type('Не удалять')
 page.once('dialog',lambda dialog:dialog.dismiss());page.locator('[data-table-rows]').fill('2');page.locator('[data-table-columns]').fill('2');page.locator('[data-table-resize]').click()
 assert page.locator('.document-prose tr').count()==5 and 'Не удалять' in page.locator('.document-prose table').text_content()
 page.once('dialog',lambda dialog:dialog.accept());page.locator('[data-table-rows]').fill('2');page.locator('[data-table-columns]').fill('2');page.locator('[data-table-resize]').click()
 assert page.locator('.document-prose tr').count()==2 and 'Не удалять' not in page.locator('.document-prose table').text_content()
 assert 'Сохраняемый текст' in page.locator('.document-prose table').text_content()
 state=page.evaluate(E+'.getJSON()');(OUT/'table-body.json').write_text(json.dumps(state,ensure_ascii=False,indent=2))
 page.locator('[data-table-close]').click();assert page.locator('[data-document-table-inspector]').is_hidden()
 page.locator('.document-prose td,.document-prose th').first.click();assert page.locator('[data-document-table-inspector]').is_visible()
 # Exercise explicit pixel width and alignment after focus moved into sidebar controls.
 page.locator('select[data-table-unit]').select_option('px');page.locator('input[data-table-width]').fill('500');page.locator('input[data-table-width]').press('Tab');page.locator('[data-table-alignment]').select_option('right')
 widths=page.locator('.document-prose table').evaluate('(e)=>({width:e.getBoundingClientRect().width,style:e.getAttribute("style"),cols:[...e.querySelectorAll("col")].map(c=>c.style.width)})')
 assert abs(widths['width']-500)<2,widths
 # Mobile top-layer inspector opens immediately and Done closes it without page overflow.
 page.set_viewport_size({'width':390,'height':844});page.locator('[data-table-close]').click();page.locator('.document-prose td,.document-prose th').first.click()
 assert page.locator('[data-document-table-inspector]').evaluate('(e)=>e.matches(":popover-open")')
 assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
 page.screenshot(path=str(OUT/'mobile-table.png'),full_page=True);page.locator('[data-table-close]').click();page.set_viewport_size({'width':1540,'height':1100})
 # Real Chromium accessibility tree exposes the actual native list marker glyphs.
 page.evaluate(E+'.commands.setContent({type:"doc",content:[{type:"paragraph",content:[{type:"text",text:"Нумерация"}]}]})')
 page.locator('.document-prose').click();page.locator('[data-document-list-style]').select_option('I')
 page.locator('[data-document-list-start]').fill('4');page.locator('[data-document-list-start]').press('Tab')
 session=page.context.new_cdp_session(page)
 marker_names=lambda:[n.get('name',{}).get('value') for n in session.send('Accessibility.getFullAXTree')['nodes'] if n.get('role',{}).get('value')=='ListMarker']
 assert 'IV. ' in marker_names(),marker_names()
 for kind,expected in [('a','d. '),('A','D. '),('i','iv. '),('I','IV. ')]:
  page.locator('[data-document-list-style]').select_option(kind);assert expected in marker_names(),(kind,marker_names())
 # Preserve decimal nesting and safe outdent through actual keyboard commands.
 page.locator('[data-document-list-style]').select_option('1');page.locator('[data-document-list-start]').fill('1');page.locator('[data-document-list-start]').press('Tab')
 page.locator('.document-prose p').first.click();page.keyboard.press('End');page.keyboard.press('Enter');page.keyboard.type('Второй');page.keyboard.press('Tab');page.keyboard.press('Shift+Tab')
 assert page.evaluate(E+'.getJSON().content[0].type')=='orderedList'
 page.screenshot(path=str(OUT/'desktop-numbering.png'),full_page=True)
 assert not errors,errors
 print(json.dumps({'browser_errors':errors,'pixel_table':widths,'markers':marker_names(),'result':'PASS'},ensure_ascii=False))
 browser.close()
