"""A selected material file must remain visibly unsaved after metadata autosave."""
import os,shutil,json
from pathlib import Path
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1];base=os.environ.get('BROWSER_BASE_URL','http://127.0.0.1:18149')
assert base.startswith('http://127.0.0.1:')
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=b.new_page()
 page.goto(base+'/accounts/login/');page.locator('#id_username').fill('student@example.test');page.locator('#id_password').fill('Demo-Archive-2027!');page.get_by_role('button',name='Войти',exact=True).click();page.goto(base+'/accounts/divisions/')
 sel=page.locator('#id_division');opts=sel.locator('option').evaluate_all('(es)=>es.filter(e=>e.value).map(e=>({id:e.value,text:e.textContent}))');sel.select_option(next(v['id'] for v in opts if 'гуманитар' in v['text'].lower()));page.get_by_role('button',name='Открыть раздел',exact=True).click()
 page.goto(base+'/research/new/');page.wait_for_function('!!document.querySelector("[data-document-widget]")?.documentEditor');page.locator('#id_title').fill('Проверка несохранённого материала');page.locator('#id_kind').select_option('MATERIAL');page.locator('#id_main_file').set_input_files(str(root/'demo/fictional-research.pdf'))
 page.wait_for_function('()=>/Сохранено автоматически|Текст и данные сохранены/.test(document.querySelector("[data-document-status]").textContent)',timeout=20000)
 warning=page.evaluate('()=>{const event=new Event("beforeunload",{cancelable:true});window.dispatchEvent(event);return event.defaultPrevented}')
 result={'selected_files':page.locator('#id_main_file').evaluate('e=>e.files.length'),'leave_warning':warning,'status':page.locator('[data-document-status]').text_content()}
 print(json.dumps(result,ensure_ascii=False),flush=True);b.close();assert warning,'Selected file loses unload protection after metadata autosave'
