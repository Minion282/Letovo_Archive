import json,shutil
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'work/fixes-v18';OUT.mkdir(exist_ok=True)
BASE='http://127.0.0.1:18138';errors=[]
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=b.new_page(viewport={'width':1440,'height':1000});page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto(BASE+'/accounts/register/student/')
 fields=page.locator('main input,main select').evaluate_all('(es)=>es.map(e=>e.name)')
 assert fields.index('archive_code')>fields.index('password2'),fields
 page.goto(BASE+'/accounts/login/');page.locator('#id_username').fill('student@example.test');page.locator('#id_password').fill('Demo-Archive-2027!');page.get_by_role('button',name='Войти',exact=True).click()
 page.goto(BASE+'/accounts/divisions/');select=page.locator('#id_division')
 if select.count():
  options=select.locator('option').evaluate_all('(es)=>es.filter(e=>e.value).map(e=>({id:e.value,text:e.textContent}))');select.select_option(next(x['id'] for x in options if 'гуманитар' in x['text'].lower()));page.get_by_role('button',name='Открыть раздел',exact=True).click()
 page.goto(BASE+'/research/new/');page.wait_for_function('!!document.querySelector("[data-document-widget]")?.documentEditor?.editor')
 assert page.locator('[data-document-list-start]').count()==0
 page.evaluate('''()=>{const e=document.querySelector('[data-document-widget]').documentEditor.editor;e.commands.setContent({type:'doc',content:[{type:'paragraph',content:[{type:'text',text:'Обычный '},{type:'text',text:'выделенный',marks:[{type:'code'}]}]}]});}''')
 sizes=page.locator('.document-prose').evaluate('(e)=>({normal:getComputedStyle(e.querySelector("p")).fontSize,code:getComputedStyle(e.querySelector("code")).fontSize})');assert sizes['normal']==sizes['code'],sizes
 page.get_by_role('button',name='Таблица',exact=True).click();panel=page.locator('[data-document-table-inspector]');expect(panel).to_be_visible()
 proof=page.evaluate('''()=>{let p=document.querySelector('[data-document-table-inspector]').getBoundingClientRect(),t=document.querySelector('.document-prose table').getBoundingClientRect();return {panelLeft:p.left,tableRight:t.right,top:p.top,height:p.height,header:document.querySelector('.site-header').getBoundingClientRect().height}}''')
 assert proof['panelLeft']>=proof['tableRight']-1,proof
 assert proof['top']>=0 and proof['top']<1000,proof
 page.screenshot(path=str(OUT/'table-right.png'))
 page.evaluate('window.scrollBy(0,150)');expect(panel).to_be_visible();assert not errors,errors
 panel.get_by_role('button',name='Готово',exact=True).click()
 from PIL import Image
 Image.new('RGB',(400,250),(110,150,180)).save(OUT/'inline.png')
 page.locator('[data-document-image-input]').set_input_files(str(OUT/'inline.png'))
 image=page.locator('.document-prose img[data-image-id]').last;expect(image).to_be_visible();image.click()
 image_panel=page.locator('[data-document-image-description]');expect(image_panel).to_be_visible()
 image_geometry=page.evaluate('''()=>{let p=document.querySelector('[data-document-image-description]').getBoundingClientRect(),i=document.querySelector('.document-prose img[data-image-id]').getBoundingClientRect();return {panel:p.left,image:i.right}}''')
 assert image_geometry['panel']>=image_geometry['image']-1,image_geometry
 page.screenshot(path=str(OUT/'image-right.png'))
 (OUT/'result.json').write_text(json.dumps({'status':'passed','errors':errors,'checks':['registration order','no list start','highlight font size','table right and scroll visibility','image upload and right properties'],'geometry':proof,'font':sizes},ensure_ascii=False,indent=2));b.close()
print('PASS five browser groups')
