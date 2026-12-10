"""Local demo QA: header actions, responsive section scrolling and logout."""
import json,os,shutil
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];BASE=os.environ.get('BROWSER_BASE_URL','http://127.0.0.1:18149').rstrip('/')
assert urlsplit(BASE).hostname in ('localhost','127.0.0.1')
OUT=ROOT/'work/header-v187';OUT.mkdir(exist_ok=True);report={'status':'running','cases':[],'javascript_errors':[]}
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
 try:
  for role in ['guest','reader','student','moderator','curator']:
   page=b.new_page(viewport={'width':1440,'height':1000});page.on('pageerror',lambda e:report['javascript_errors'].append(str(e)))
   if role!='guest':
    page.goto(BASE+'/accounts/login/');page.locator('#id_username').fill('reader.audit187@example.test' if role=='reader' else role+'@example.test');page.locator('#id_password').fill('Demo-Archive-2027!');page.get_by_role('button',name='Войти',exact=True).click()
   page.goto(BASE+'/catalog/')
   for theme in ['letovo','forest','blue','burgundy']:
    page.evaluate('(theme)=>document.documentElement.dataset.theme=theme',theme)
    for width,height in [(1440,1000),(1280,900),(768,900),(390,844),(390,400)]:
     page.set_viewport_size({'width':width,'height':height});mobile=width<1200
     if mobile:
      menu=page.locator('.mobile-menu');
      if not menu.evaluate('e=>e.open'):menu.locator('summary').click()
     container=page.locator('.mobile-account-actions' if mobile else '.header-account-actions');buttons=container.locator('.header-account-button');expect(buttons).to_have_count(1 if role=='guest' else 2)
     for button in buttons.all():
      expect(button).to_be_visible();style=button.evaluate('e=>{const s=getComputedStyle(e);return {bg:s.backgroundColor,color:s.color,margin:s.marginLeft,height:e.getBoundingClientRect().height,bottom:e.getBoundingClientRect().bottom}}')
      assert style['bg']=='rgb(250, 195, 20)' and style['color']=='rgb(13, 44, 84)',(role,theme,width,style)
      assert style['margin']=='0px' and style['height']>=(44 if mobile else 38) and style['bottom']<=height,(role,theme,width,style)
     assert container.evaluate('e=>getComputedStyle(e).borderTopWidth')=='0px'
     if role!='guest':
      a,c=[x.bounding_box() for x in buttons.all()];gap=c['y']-a['y']-a['height'] if mobile else c['x']-a['x']-a['width'];assert gap>=(12 if mobile else 20),(role,theme,width,gap)
      assert not container.locator('.account-link').count()
     scroller=page.locator('.mobile-division-scroll' if mobile else '.desktop-division-scroll');count=scroller.locator('.header-division-link').count()
     if not mobile:
      assert scroller.locator('.header-division-link').first.evaluate('e=>e.getBoundingClientRect().width')==166
     if count>5:
      scroller.locator('.header-division-link').first.focus();page.keyboard.press('End');assert scroller.locator('.header-division-link').last.evaluate('e=>e===document.activeElement')
      scroller.locator('.header-division-link').last.evaluate('e=>{const p=e.parentElement,a=p.getBoundingClientRect(),b=e.getBoundingClientRect();if(b.bottom>a.bottom+1||b.right>a.right+1)throw Error("Last section is clipped") }')
     assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(role,theme,width)
     report['cases'].append({'role':role,'theme':theme,'viewport':[width,height],'sections':count})
     if theme=='letovo' and width in (1440,390) and height!=400 and role in ('guest','curator'):
      page.evaluate('document.activeElement?.blur()');scroller.evaluate('e=>e.scrollTo({left:0,top:0,behavior:"instant"})');page.wait_for_timeout(100);page.screenshot(path=str(OUT/f'{role}-{width}.png'))
   if role!='guest':
    page.set_viewport_size({'width':1440,'height':1000});page.locator('.header-account-actions a').click();assert urlsplit(page.url).path=='/accounts/profile/';expect(page.locator('h1')).to_be_visible()
    page.set_viewport_size({'width':390,'height':844});page.locator('.mobile-menu summary').click();page.locator('.mobile-account-actions button').click();page.wait_for_load_state();expect(page.locator('.header-account-actions .header-login')).to_have_count(1)
   page.context.close()
  assert not report['javascript_errors'];report['status']='passed'
 except Exception as e:report['status']='failed';report['failure']=repr(e);raise
 finally:(OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));b.close()
print(json.dumps({'cases':len(report['cases']),'roles':5,'themes':4,'status':report['status'],'javascript_errors':report['javascript_errors']}))
