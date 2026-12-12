"""Local-fictional browser proof for supplementary uploads and three-role covers."""
import io,json,os,re,shutil
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'work'/'assets-browser-v16';BASE=os.environ.get('BROWSER_BASE_URL','http://127.0.0.1:18117').rstrip('/')
if urlparse(BASE).hostname not in ('localhost','127.0.0.1'):raise SystemExit('Use only the isolated local fictional QA database.')
import sys
sys.path.insert(0,str(ROOT))
os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings')
import django
django.setup()
from accounts.models import User,Membership
from archive.models import ArchiveSettings,Section
from research.services import save_draft
from research.models import Work
from PIL import Image


def run():
 OUT.mkdir(parents=True,exist_ok=True);stamp=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S');title='Дополнительные материалы V1.6 '+stamp
 student_user=User.objects.get(email='student@example.test');membership=Membership.objects.filter(user=student_user,division__name__icontains='гуманитар').first();section=Section.objects.filter(division=membership.division,is_active=True,is_deleted=False).first()
 work=save_draft(student_user,None,{'division':membership.division,'title':title,'abstract':'Проверка нескольких приложений и фотографии карточки.','kind':'RESEARCH','research_year':2005,'section':section,'keywords':'материалы, фотография','body':{'type':'doc','content':[{'type':'paragraph','content':[{'type':'text','text':'Исследовательский текст с дополнительными файлами и независимой фотографией карточки.'}]}]},'annotations':[]})
 path=f'/research/{work.pk}/';original_policy=ArchiveSettings.objects.get(pk=1).allow_card_images
 assert original_policy,'QA requires photos enabled before starting; restore the shared fixture policy first.'
 landscape=OUT/'landscape.png';picture=Image.new('RGB',(2000,1200),(185,210,225));picture.paste((88,118,148),(0,600,2000,1200));picture.save(landscape)
 minimum=OUT/'minimum.webp';Image.new('RGB',(1200,675),(210,185,225)).save(minimum)
 rotated=OUT/'rotated.jpg';portrait=Image.new('RGB',(800,1600),(225,210,185));exif=portrait.getexif();exif[274]=6;portrait.save(rotated,exif=exif)
 small=OUT/'small.png';Image.new('RGB',(1199,675)).save(small)
 report={'base':BASE,'work_id':str(work.pk),'passed':[],'javascript_errors':[],'proof':{}}
 def save():(OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 def record(message,**proof):report['passed'].append(message);report['proof'].update(proof);save();print('PASS',message,flush=True)
 try:
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pages={role:browser.new_page(viewport={'width':1440,'height':1100}) for role in ('student','moderator','curator','guest')}
   for page in pages.values():page.set_default_timeout(20000);page.on('pageerror',lambda e:report['javascript_errors'].append(str(e)));page.on('dialog',lambda d:d.accept())
   student,moderator,curator,guest=[pages[r] for r in ('student','moderator','curator','guest')]
   def go(page,route):
    response=page.goto(BASE+route,wait_until='domcontentloaded');assert response and response.status==200,(route,response.status if response else None)
   def login(page,role):
    go(page,'/accounts/login/');page.locator('#id_username').fill(role+'@example.test');page.locator('#id_password').fill('Demo-Archive-2027!');page.locator('main button[type=submit]').click()
    if role!='curator':
     go(page,'/accounts/divisions/');field=page.locator('#id_division')
     if field.count():
      field.select_option(str(membership.division_id));page.get_by_role('button',name='Открыть раздел',exact=True).click()
   def check_errors(page):assert page.locator('.errorlist').count()==0,page.locator('.errorlist').all_text_contents()
   def cover(page,file,interact=False):
    field=page.locator('#id_cover_image') if page.locator('#id_cover_image').count() else page.locator('#id_review_cover_image')
    previous=field.input_value()
    page.locator('[data-assets-cover-file]').set_input_files(str(file))
    editor=page.get_by_role('dialog',name='Обрезка фотографии');expect(editor).to_be_visible()
    expect(field).to_have_value(previous)
    canvas=editor.locator('canvas');zoom=editor.get_by_role('slider')
    assert canvas.evaluate('(canvas)=>[canvas.width,canvas.height]')==[1200,675]
    if file==minimum:expect(zoom).to_be_disabled()
    if interact:
     rect=editor.bounding_box();assert rect['x']>=0 and rect['x']+rect['width']<=page.viewport_size['width']
     pixel=lambda:canvas.evaluate('(canvas)=>Array.from(canvas.getContext("2d").getImageData(600,350,1,1).data)')
     initial=pixel();box=canvas.bounding_box();x=box['x']+box['width']/2;y=box['y']+box['height']/2
     page.mouse.move(x,y);page.mouse.down();page.mouse.move(x,y+box['height']/3,steps=4);page.mouse.up()
     assert pixel()!=initial
     zoom.press('End');assert int(zoom.input_value())==int(zoom.get_attribute('max'))>100
     zoom.press('Home');assert zoom.input_value()=='100'
     session=page.context.new_cdp_session(page)
     try:
      session.send('Emulation.setTouchEmulationEnabled',{'enabled':True,'maxTouchPoints':2})
      touch=lambda x,y,identity:{'x':x,'y':y,'id':identity}
      session.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[touch(x-20,y,1),touch(x+20,y,2)]})
      session.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[touch(x-38,y,1),touch(x+38,y,2)]})
      session.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]})
      assert int(zoom.input_value())>100
     finally:
      session.send('Emulation.setTouchEmulationEnabled',{'enabled':False});session.detach()
    selected_pixel=canvas.evaluate('(canvas)=>Array.from(canvas.getContext("2d").getImageData(600,350,1,1).data).slice(0,3)')
    editor.get_by_role('button',name='Применить обрезку').click()
    expect(page.locator('[data-assets-cover-preview]')).to_be_visible()
    page.wait_for_function('()=>!document.querySelector("[data-assets-cover-add]")?.disabled')
    value=field.input_value();assert value and value!=previous
    preview=page.locator('[data-assets-cover-preview]').get_attribute('src')
    response=page.request.get(BASE+preview);assert response.status==200
    with Image.open(io.BytesIO(response.body())) as result:
     assert result.size==(1200,675)
     assert all(abs(source-saved)<6 for source,saved in zip(selected_pixel,result.convert('RGB').getpixel((600,350))))
    return value,preview
   for role in ('student','moderator','curator'):login(pages[role],role)
   go(student,'/research/new/');original_url=student.url
   student.locator('[data-assets-cover-file]').set_input_files(str(small));expect(student.locator('[data-cover-error]')).to_contain_text('1200 × 675')
   student.locator('[data-assets-cover-file]').set_input_files(str(landscape));dialog=student.get_by_role('dialog',name='Обрезка фотографии');expect(dialog).to_be_visible()
   student.keyboard.press('Escape');expect(dialog).not_to_be_visible();expect(student.locator('[data-assets-cover-add]')).to_be_enabled();expect(student.locator('#id_cover_image')).to_have_value('');assert student.url==original_url
   student.set_viewport_size({'width':320,'height':650});cover(student,landscape,interact=True)
   assert student.url!=original_url
   student.set_viewport_size({'width':1440,'height':1100})
   record('A small original is rejected and cancelling retains the new-work form; a mobile-sized crop prepares the draft only on confirmation')
   go(student,path+'edit/');page_root=student.locator('[data-research-assets]');expect(page_root).to_be_visible()
   student.locator('[data-assets-files]').set_input_files([str(ROOT/'demo/fictional-research.pdf'),str(ROOT/'demo/fictional-research.docx')]);expect(student.locator('[data-assets-list] [data-asset-id]')).to_have_count(2);expect(student.locator('[data-assets-add]')).to_have_text('Добавить ещё')
   student_cover,student_url=cover(student,landscape,interact=True);ids=json.loads(student.locator('#id_attachments').input_value());urls=student.locator('[data-assets-list] a').evaluate_all('(items)=>items.map(x=>x.getAttribute("href"))')
   student.get_by_role('button',name='Сохранить черновик',exact=True).click();student.wait_for_url(re.compile(r'/research/[^/]+/$'));check_errors(student)
   assert guest.request.get(BASE+student_url).status==404
   for url in urls:assert guest.request.get(BASE+url).status==404
   assert moderator.request.get(BASE+student_url).status==404
   record('Student uploads two supplemental files and a cover through actual controls; Add more appears and orphan/private URLs stay private',attachments=ids,student_cover=student_cover)
   go(student,path+'submit/');student.locator('#id_confirm').check();student.get_by_role('button',name='Подтвердить отправку',exact=True).click();check_errors(student)
   go(moderator,path+'decision/');moderator_cover,moderator_url=cover(moderator,minimum);assert moderator_cover!=student_cover
   moderator.locator('#id_action').select_option('APPROVED');moderator.locator('#id_confirm').check();moderator.get_by_role('button',name='Подтвердить решение',exact=True).click();check_errors(moderator)
   for url in urls:
    response=guest.request.get(BASE+url);assert response.status==200;assert 'attachment' in response.headers.get('content-disposition','');assert response.headers.get('x-content-type-options')=='nosniff'
   assert guest.request.get(BASE+moderator_url).status==200;assert guest.request.get(BASE+student_url).status==404
   record('Assigned moderator replaces the photo atomically with approval; only selected published cover and supplements become public',moderator_cover=moderator_cover)
   go(curator,path+'edit/');curator_cover,curator_url=cover(curator,rotated);curator.get_by_role('button',name='Сохранить новую редакцию',exact=True).click();curator.wait_for_url(re.compile(r'/research/[^/]+/$'));check_errors(curator)
   assert guest.request.get(BASE+curator_url).status==200;assert guest.request.get(BASE+moderator_url).status==404
   go(guest,'/catalog/?q='+title);card=guest.locator('.work-card').filter(has=guest.locator('a[href="/research/public/'+str(work.pk)+'/"]')).first;expect(card.locator('img.card-cover')).to_have_count(1)
   geometry=card.evaluate('(card)=>({image:card.querySelector(".card-cover").getBoundingClientRect().bottom,title:card.querySelector("h3").getBoundingClientRect().top})');assert geometry['image']<=geometry['title']
   record('Curator replaces a published cover with a new immutable revision; the photo appears above the catalog card title',curator_cover=curator_cover,card_geometry=geometry)
   # Coordinate shared-flag testing with other QA flows by waiting for an explicit local marker.
   if os.environ.get('ASSETS_SKIP_POLICY_TOGGLE')!='1':
    go(curator,'/manage/settings/organization/');curator.locator('#id_allow_card_images').uncheck();curator.locator('main button[type=submit]').click();check_errors(curator)
    assert guest.request.get(BASE+curator_url).status==404
    go(guest,'/catalog/?q='+title);expect(guest.locator('.work-card').filter(has=guest.locator('a[href="/research/public/'+str(work.pk)+'/"]')).first.locator('img.card-cover')).to_have_count(0)
    go(curator,'/manage/settings/organization/');curator.locator('#id_allow_card_images').check();curator.locator('main button[type=submit]').click();check_errors(curator)
    assert guest.request.get(BASE+curator_url).status==200
    record('Curator hides all existing card photos without deletion; direct public photo URLs close and re-enabling restores the photo')
   assert not report['javascript_errors'],report['javascript_errors'];report['status']='passed';save();browser.close()
 except Exception as exc:
  report['status']='failed';report['failure']=type(exc).__name__+': '+str(exc);save();raise
 finally:
  ArchiveSettings.objects.filter(pk=1).update(allow_card_images=original_policy)
 print(json.dumps({'checks':len(report['passed']),'work_id':str(work.pk),'javascript_errors':report['javascript_errors']}))
if __name__=='__main__':run()
