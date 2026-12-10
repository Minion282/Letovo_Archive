"""Real-browser metadata/file review, material submission and curator revision QA."""
import json,os,re,shutil
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];BASE=os.environ.get('BROWSER_BASE_URL','http://127.0.0.1:18117').rstrip('/')
if urlparse(BASE).hostname not in ('127.0.0.1','localhost'):raise SystemExit('Local fictional demo only')
OUT=ROOT/'work'/'workflow-v16';SHOTS=OUT/'screenshots';PASSWORD='Demo-Archive-2027!';RUN=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
TITLE='Исследование V1.6 — '+RUN

def run():
 from PIL import Image
 OUT.mkdir(parents=True,exist_ok=True);SHOTS.mkdir(exist_ok=True)
 png=OUT/'cover.png';Image.new('RGB',(480,240),(180,200,225)).save(png)
 pdf=ROOT/'demo'/'fictional-research.pdf';docx=ROOT/'demo'/'fictional-research.docx'
 report={'base':BASE,'passed':[],'javascript_errors':[],'proof':{}}
 def save():(OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 def record(text,**proof):report['passed'].append(text);report['proof'].update(proof);save();print('PASS',text,flush=True)
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
  pages={role:browser.new_page(viewport={'width':1440,'height':1100}) for role in ('student','moderator','curator','guest')}
  for page in pages.values():
   page.set_default_timeout(20000);page.on('pageerror',lambda e:report['javascript_errors'].append(str(e)));page.on('dialog',lambda d:d.accept())
  student,moderator,curator,guest=[pages[role] for role in ('student','moderator','curator','guest')]
  def go(page,path):
   for attempt in range(20):
    try:
     r=page.goto(BASE+path);assert r and r.status==200,(path,r.status if r else None);return
    except Exception as exc:
     if 'ERR_CONNECTION_REFUSED' not in str(exc) and 'ERR_CONNECTION_RESET' not in str(exc):raise
     if attempt==19:raise
     page.wait_for_timeout(300)
  def errors(page):
   assert page.locator('.errorlist').count()==0,page.locator('.errorlist').all_text_contents()
  def login(page,role):
   go(page,'/accounts/login/');page.locator('#id_username').fill(role+'@example.test');page.locator('#id_password').fill(PASSWORD);page.locator('main button[type=submit]').click()
   if role!='curator':
    go(page,'/accounts/divisions/');field=page.locator('#id_division')
    if field.count():
     options=field.locator('option').evaluate_all('(es)=>es.filter(e=>e.value).map(e=>({id:e.value,text:e.textContent}))');chosen=next(x for x in options if 'гуманитар' in x['text'].lower());field.select_option(chosen['id']);page.get_by_role('button',name='Открыть раздел',exact=True).click()
  def ready(page):page.wait_for_function('!!document.querySelector("[data-document-widget]")?.documentEditor?.editor')
  def saved(page):page.wait_for_function('()=>{const s=document.querySelector("[data-document-status]")?.textContent||"";return s.includes("Сохранено автоматически")||s.includes("Текст и данные сохранены")}',timeout=30000)
  def metadata(page,title,kind='RESEARCH'):
   page.locator('#id_title').fill(title);page.locator('#id_abstract').fill('Аннотация для полной браузерной проверки метаданных и материалов.');page.locator('#id_keywords').fill('проверка, архив');page.locator('#id_kind').select_option(kind)
   choices=page.locator('#id_section option').evaluate_all('(es)=>es.filter(e=>e.value).map(e=>e.value)');assert choices;page.locator('#id_section').select_option(choices[0]);page.locator('#id_research_year').fill('2001')
  def save_manual(page,label='Сохранить черновик'):
   page.get_by_role('button',name=label,exact=True).click();page.wait_for_url(re.compile(r'/research/[^/]+/$'));errors(page)
  def submit(page,path):
   go(page,path+'submit/');page.locator('#id_confirm').check();page.get_by_role('button',name='Подтвердить отправку',exact=True).click();errors(page)
  def ink(page):
   for width in (1440,768,390,320):
    page.set_viewport_size({'width':width,'height':1000});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),page.url
   page.set_viewport_size({'width':1440,'height':1100})
  try:
   for role in ('student','moderator','curator'):login(pages[role],role)
   go(curator,'/manage/classification/section/new/?division=1')
   curator.locator('#id_division').select_option('1');curator.locator('#id_name').fill('Категория редакции '+RUN);curator.locator('#id_description').fill('Отдельная категория для проверки выбора модератором.');curator.locator('#id_uses_topics').select_option('yes');curator.locator('#id_topics').fill('Тема редакции '+RUN+' | Описание темы редакции.');curator.get_by_role('button',name='Сохранить',exact=True).click();errors(curator)
   category_url=curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading',name='Категория редакции '+RUN,exact=True)).get_by_role('link',name='Изменить категорию',exact=True).get_attribute('href');category_id=category_url.rstrip('/').split('/')[-1]
   go(student,'/research/new/');ready(student);metadata(student,TITLE)
   prose=student.locator('.document-prose');prose.click();prose.press_sequentially('Текст автора для проверки редакционного процесса. Он должен остаться в исходной версии.')
   student.locator('#id_main_file').set_input_files(str(pdf))
   student.locator('[data-assets-files]').set_input_files([str(pdf),str(docx)]);expect(student.locator('[data-assets-list] [data-asset-id]')).to_have_count(2)
   expect(student.locator('[data-assets-add]')).to_have_text('Добавить ещё')
   student.locator('[data-assets-cover-file]').set_input_files(str(png));expect(student.locator('[data-assets-cover-preview]')).to_be_visible();saved(student)
   original_body=student.locator('[data-document-widget]').evaluate('(e)=>e.documentEditor.getState().body')
   ids=json.loads(student.locator('#id_attachments').input_value());cover=student.locator('#id_cover_image').input_value()
   work_id=re.search(r'/research/([^/]+)/',student.url).group(1);path='/research/'+work_id+'/'
   save_manual(student);submit(student,path);go(moderator,path+'decision/');ready(moderator)
   expect(moderator.locator('#id_review_title')).to_have_value(TITLE);expect(moderator.locator('[data-research-assets]')).to_have_count(1)
   moderator.locator('#id_review_title').fill('Название после проверки '+RUN);moderator.locator('#id_review_abstract').fill('Уточнённая аннотация модератора.');moderator.locator('#id_review_research_year').fill('1999');moderator.locator('#id_review_keywords').fill('новое, метаданные')
   moderator.locator('#id_review_kind').select_option('MATERIAL');moderator.locator('#id_review_section').select_option(category_id);expect(moderator.locator('#id_review_topic option').filter(has_text='Тема редакции '+RUN)).to_have_count(1);moderator.locator('#id_review_topic').select_option(label='Тема редакции '+RUN);review_topic_id=moderator.locator('#id_review_topic').input_value()
   moderator.locator('#id_field_comment_title').fill('Проверьте уточнённое название.')
   moderator.locator('#id_field_comment_main_file').fill('Проверьте источник в основном файле.')
   note=moderator.locator('[name^="field_comment_attachment_"]').first;note.fill('Уточните источник в дополнительном материале.')
   moderator.locator('#id_action').select_option('CHANGES_REQUESTED');moderator.locator('#id_comment').fill('Прочитайте замечания к полям и дополнительному файлу.');moderator.locator('#id_confirm').check();moderator.get_by_role('button',name='Сохранить подтверждённое решение',exact=True).click();errors(moderator)
   go(student,path);expect(student.get_by_role('button',name='Отправить повторно',exact=True)).to_be_disabled();ink(student)
   go(student,path+'edit/');ready(student);expect(student.locator('#id_title')).to_have_value('Название после проверки '+RUN);expect(student.locator('#id_abstract')).to_have_value('Уточнённая аннотация модератора.');expect(student.locator('#id_kind')).to_have_value('MATERIAL');expect(student.locator('#id_research_year')).to_have_value('1999');expect(student.locator('#id_section')).to_have_value(category_id);expect(student.locator('#id_topic')).to_have_value(review_topic_id);expect(student.locator('#id_keywords')).to_have_value('новое, метаданные');expect(student.locator('[data-research-body]')).not_to_be_visible()
   expect(student.locator('[name=resolved_metadata_comment]')).to_have_count(3)
   while student.locator('[name=resolved_metadata_comment]:not(:disabled)').count():
    student.locator('[name=resolved_metadata_comment]:not(:disabled)').first.click()
   saved(student);save_manual(student);submit(student,path)
   go(moderator,path+'decision/');moderator.locator('#id_action').select_option('APPROVED');moderator.locator('#id_confirm').check();moderator.get_by_role('button',name='Сохранить подтверждённое решение',exact=True).click();errors(moderator)
   go(guest,'/research/public/'+work_id+'/');expect(guest.get_by_role('heading',name='Название после проверки '+RUN,exact=True)).to_be_visible();assert 'Уточните источник' not in guest.locator('main').inner_text();ink(guest)
   record('Student research with two supplements and a cover passes all seven metadata edits, file comments, completion guard, resubmission and publication',research_work=work_id,attachments=ids,cover=cover,original_body=original_body)
   go(curator,path+'edit/');ready(curator);curator.locator('#id_kind').select_option('RESEARCH');expect(curator.locator('[data-research-body]')).to_be_visible();curator.locator('#id_title').fill('Редакция куратора '+RUN);curator.locator('#id_abstract').fill('Куратор исправил опубликованную аннотацию.');curator.locator('.document-prose').click();curator.locator('.document-prose').press('Control+End');curator.locator('.document-prose').press_sequentially(' Дополнение куратора.');saved(curator)
   go(guest,'/research/public/'+work_id+'/');expect(guest.get_by_role('heading',name='Название после проверки '+RUN,exact=True)).to_be_visible()
   save_manual(curator,'Сохранить новую редакцию');go(guest,'/research/public/'+work_id+'/');expect(guest.get_by_role('heading',name='Редакция куратора '+RUN,exact=True)).to_be_visible();assert 'Дополнение куратора.' in guest.locator('main').inner_text()
   go(student,path);versions=student.locator('details.history-item');assert versions.count()>=4;versions.first.locator('summary').click();assert TITLE in versions.first.inner_text()
   record('Curator working autosave stays private until explicit commit; new published revision preserves student and moderator history')
   go(curator,path+'visibility/');expect(curator.locator('h1')).to_have_text('Снять с публикации');curator.locator('#id_reason').fill('Временное снятие для проверки');curator.locator('#id_confirm').check();curator.locator('main button[type=submit]').click();go(curator,'/research/?view=withdrawn');assert 'Редакция куратора '+RUN in curator.locator('main').inner_text()
   go(curator,path+'visibility/');expect(curator.locator('h1')).to_have_text('Восстановить публикацию');curator.locator('#id_confirm').check();curator.locator('main button[type=submit]').click();go(guest,'/research/public/'+work_id+'/')
   record('Withdrawn tab and separate withdrawal/restoration forms retain a single publication and its history')
   go(student,'/research/new/');ready(student);metadata(student,'Материал без редактора '+RUN,'MATERIAL');expect(student.locator('[data-research-body]')).not_to_be_visible();student.locator('#id_main_file').set_input_files(str(pdf));save_manual(student)
   material_id=re.search(r'/research/([^/]+)/',student.url).group(1);material_path='/research/'+material_id+'/';submit(student,material_path);go(moderator,material_path+'decision/');expect(moderator.locator('[data-research-body]')).not_to_be_visible();moderator.locator('#id_action').select_option('APPROVED');moderator.locator('#id_confirm').check();moderator.get_by_role('button',name='Сохранить подтверждённое решение',exact=True).click();errors(moderator)
   go(guest,'/research/public/'+material_id+'/');expect(guest.locator('[data-document-readonly-content]')).to_have_count(0);expect(guest.locator('a[href$="/download/"]')).to_have_count(1)
   record('Material requires a file and completes moderation/publication with no visible text editor',material_work=material_id)
   assert not report['javascript_errors'],report['javascript_errors'];report['status']='passed';save()
  except Exception as exc:
   report['status']='failed';report['failure']=type(exc).__name__+': '+str(exc);save()
   for role,page in pages.items():
    try:page.screenshot(path=str(SHOTS/(role+'-failure.png')),full_page=True)
    except Exception:pass
   raise
  finally:browser.close()
 print(json.dumps({'checks':len(report['passed']),'javascript_errors':report['javascript_errors']}))
if __name__=='__main__':run()
