"""Read-only, stress-content document workflow audit on an isolated demo.

Uses the fictional fixture manifest created by the independent workflow checks.
Visits real author/moderator/curator/public pages and deliberately invalid forms.
No successful work/content mutation is performed; login writes ordinary sessions.
"""
import json, os, re, shutil
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
BASE=os.environ.get('BROWSER_BASE_URL','http://127.0.0.1:18107').rstrip('/')
OUT=ROOT/'work'/'document-ui-v15'
SHOTS=ROOT/'docs'/'screenshots-v1.5'/'document'
WIDTHS=[1440,1280,1024,768,390,320]
if urlparse(BASE).hostname not in ('127.0.0.1','localhost'):
    raise SystemExit('Use an isolated local fictional demo instance.')

GEOMETRY=r'''() => {
 const issues=[],textProof=[], main=document.querySelector('main');
 const visible=e=>{const s=getComputedStyle(e);return !!e.getClientRects().length&&s.display!=='none'&&s.visibility!=='hidden'};
 const box=e=>e.getBoundingClientRect();
 const short=e=>e.id||e.className||e.tagName;
 const scroller=e=>{for(let p=e;p&&p!==document.body;p=p.parentElement){const s=getComputedStyle(p);if(/auto|scroll/.test(s.overflowX)&&p.scrollWidth>p.clientWidth+1)return true;}return false;};
 if(document.documentElement.scrollWidth>innerWidth+1)issues.push('Page overflows horizontally');
 for(const group of main.querySelectorAll('.field-grid,.document-image-controls,.document-heading,.document-sidebar-head,.document-comment-actions,.document-image-inspector-heading')){
  if(!visible(group))continue;
  const children=[...group.children].filter(visible);
  for(let i=0;i<children.length;i++)for(let j=i+1;j<children.length;j++){
   const a=box(children[i]),b=box(children[j]);
   if(Math.min(a.right,b.right)-Math.max(a.left,b.left)>2&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>2)issues.push('Sibling overlap in '+short(group));
  }
 }
 const walker=document.createTreeWalker(main,NodeFilter.SHOW_TEXT);let node,words=0;
 while(node=walker.nextNode()){
  const parent=node.parentElement;if(!parent||!visible(parent)||parent.closest('script,style,select,textarea,[hidden],.sr-only')||scroller(parent))continue;
  const boundary=parent.closest('h1,h2,h3,h4,p,label,button,.badge,.helptext,.notice,.errorlist,summary,dd,dt,.document-comment-quote,.document-status')||parent;
  if(!visible(boundary))continue;const bounds=box(boundary);
  // Whitespace can hang beyond a pre-wrap line without painted glyphs.
  for(const match of node.textContent.matchAll(/\S+/g)){
   const range=document.createRange();range.setStart(node,match.index);range.setEnd(node,match.index+match[0].length);words++;
   for(const rect of range.getClientRects()){
    if(!rect.width||!rect.height)continue;
    if(rect.left<bounds.left-1.5||rect.right>bounds.right+1.5){
     issues.push('Visible text escapes '+short(boundary)+': '+match[0].slice(0,70));
     textProof.push({text:match[0].slice(0,100),boundary:{left:bounds.left,right:bounds.right},glyph:{left:rect.left,right:rect.right}});break;
    }
   }
  }
 }
 const paper=document.querySelector('.document-prose')||document.querySelector('[data-document-readonly-content]');let documentMeasure=null;
 if(paper){const edit=paper.classList.contains('document-prose'),surface=edit?paper.closest('[data-document-surface]'):paper,s=getComputedStyle(paper),r=box(surface);documentMeasure={paper:r.width,text:edit?box(paper).width-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight):box(paper.firstElementChild).width};}
 const fields=[...main.querySelectorAll('.editor-section')];const sectionGaps=fields.slice(1).map((e,i)=>box(e).top-box(fields[i]).bottom);
 const first=main.querySelector('.editor-section');const items=first?[...first.children].filter(visible):[];const fieldGaps=items.slice(1).map((e,i)=>box(e).top-box(items[i]).bottom);
 if(sectionGaps.some(g=>g>40||g<20))issues.push('Inconsistent editor section gaps: '+sectionGaps);
 if(fieldGaps.some(g=>g>28||g<12))issues.push('Inconsistent editor field gaps: '+fieldGaps);
 const events=[...main.querySelectorAll('article.history-item')];if(events.length>1&&events.slice(1).some((e,i)=>box(e).top-box(events[i]).bottom<12))issues.push('Event cards touch each other');
 const hiddenInvalid=[...main.querySelectorAll('[hidden] input')].filter(e=>e.willValidate&&!e.disabled&&!e.validity.valid).map(short);
 if(hiddenInvalid.length)issues.push('Hidden form controls can block submission: '+hiddenInvalid);
 return {viewport:innerWidth,pageWidth:document.documentElement.scrollWidth,wordsChecked:words,issues:[...new Set(issues)],textProof:textProof.slice(0,8),documentMeasure,sectionGaps,fieldGaps};
}'''

def run():
 OUT.mkdir(parents=True,exist_ok=True);SHOTS.mkdir(parents=True,exist_ok=True)
 fixture=json.loads((ROOT/'work'/'v15stress'/'fixtures.json').read_text())
 metadata=json.loads((ROOT/'work'/'v15stress'/'fixtures-metadata.json').read_text())
 pending=fixture['pending']['work_id'];returned=fixture['returned']['work_id']
 published=metadata.get('work_id') or metadata.get('work',{}).get('id')
 if not published:
  # The manifest stores normal paths too; accept the recorded identity only.
  published=re.search(r'[0-9a-f]{8}-[0-9a-f-]{27}',json.dumps(metadata)).group(0)
 report={'base':BASE,'checks':[],'screenshots':[],'javascript_errors':[],'failures':[]}
 def persist(): (OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
 with sync_playwright() as engine:
  browser=engine.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
  pages={role:browser.new_page(viewport={'width':1440,'height':1100}) for role in ['student','moderator','curator','guest']}
  for page in pages.values():
   page.set_default_timeout(20000);page.on('pageerror',lambda error:report['javascript_errors'].append(str(error)));page.on('dialog',lambda dialog:dialog.accept())
  def go(page,path,status=200):
   response=page.goto(BASE+path,wait_until='networkidle');assert response and response.status==status,(path,response.status if response else None)
   page.evaluate('document.fonts.ready')
   if page.locator('[data-document-widget]').count():page.wait_for_function('!!document.querySelector("[data-document-widget]")?.documentEditor?.editor')
  for role in ['student','moderator','curator']:
   page=pages[role];go(page,'/accounts/login/');page.locator('#id_username').fill(role+'@example.test');page.locator('#id_password').fill('Demo-Archive-2027!');page.locator('main button[type=submit]').click()
   if role!='curator':
    go(page,'/accounts/divisions/');select=page.locator('#id_division')
    if select.count():
     options=select.locator('option').evaluate_all('(els)=>els.filter(e=>e.value).map(e=>({value:e.value,text:e.textContent}))');select.select_option(next(e['value'] for e in options if 'гуманитар' in e['text'].lower()));page.get_by_role('button',name='Открыть раздел',exact=True).click()
  go(pages['student'],'/research/'+returned+'/');restore=pages['student'].locator('a[href$="/restore-review/"]').first.get_attribute('href')
  cases=[
   ('student','new-editor','/research/new/',200,None),
   ('student','returned-editor','/research/'+returned+'/edit/',200,None),
   ('student','returned-detail-history','/research/'+returned+'/',200,'history'),
   ('student','blocked-submit','/research/'+returned+'/submit/',200,None),
   ('student','restore-review',restore,200,None),
   ('student','pending-detail','/research/'+pending+'/',200,None),
   ('student','recall-confirmation','/research/'+pending+'/recall/',200,None),
   ('student','already-submitted','/research/'+pending+'/submit/',409,None),
   ('moderator','pending-detail','/research/'+pending+'/',200,None),
   ('moderator','decision','/research/'+pending+'/decision/',200,None),
   ('moderator','decision-errors','/research/'+pending+'/decision/',200,'decision-errors'),
   ('curator','published-history','/research/'+published+'/',200,'history'),
   ('curator','visibility-confirmation','/research/'+published+'/visibility/',200,None),
   ('guest','publication','/research/public/'+published+'/',200,None),
  ]
  for role,name,path,status,action in cases:
   page=pages[role];page.set_viewport_size({'width':1440,'height':1100});go(page,path,status)
   if action=='history':page.locator('details.history-item').evaluate_all('(els)=>els.forEach(e=>e.open=true)')
   if action=='decision-errors':
    page.locator('#id_review_title').fill('');page.locator('#id_action').select_option('CHANGES_REQUESTED');page.locator('main form').evaluate('(e)=>e.noValidate=true');page.get_by_role('button',name='Сохранить подтверждённое решение',exact=True).click();page.wait_for_load_state('networkidle');assert page.locator('.errorlist').count()>=2
   for width in WIDTHS:
    page.set_viewport_size({'width':width,'height':1100 if width>=768 else 844});page.evaluate('document.fonts.ready');page.evaluate('window.scrollTo(0,0)');metrics=page.evaluate(GEOMETRY)
    item={'role':role,'page':name,'path':path,'width':width,**metrics};report['checks'].append(item)
    if metrics['issues']:report['failures'].append(item)
    if width in (1440,390) and name in ('new-editor','returned-detail-history','decision','decision-errors','publication'):
     if name=='new-editor':target=page.locator('.editor-section').first
     elif name.startswith('decision'):target=page.locator('.document-review-metadata')
     elif name=='returned-detail-history':target=page.locator('article.history-item').last
     else:target=page.locator('main h1')
     filename=f'{role}-{name}-{width}.jpg';target.screenshot(path=str(SHOTS/filename),type='jpeg',quality=78,style='.site-header,.dashboard-return,.skip-link{visibility:hidden!important}');report['screenshots'].append(str((SHOTS/filename).relative_to(ROOT)))
    persist()
   print('PASS' if not any(x['page']==name and x['role']==role for x in report['failures']) else 'FAIL',role,name,flush=True)
  assert not report['failures'],[(x['role'],x['page'],x['width'],x['issues'][:3]) for x in report['failures']]
  assert not report['javascript_errors'],report['javascript_errors']
  # All surfaces use the same paper at the same viewport size.
  papers={width:[] for width in WIDTHS}
  for check in report['checks']:
   if check['documentMeasure']:papers[check['width']].append(check['documentMeasure'])
  for width,measures in papers.items():
   assert len({round(v['paper'],1) for v in measures})==1,(width,measures)
   assert len({round(v['text'],1) for v in measures})==1,(width,measures)
  report['paper_consistency']=papers;report['status']='passed';persist();browser.close()
 print(json.dumps({'checks':len(report['checks']),'screenshots':len(report['screenshots']),'javascript_errors':report['javascript_errors'],'failures':len(report['failures'])}),flush=True)

if __name__=='__main__':run()
