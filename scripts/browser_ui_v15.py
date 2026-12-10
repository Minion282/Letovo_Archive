"""Read-only audit of real V1.5 general pages, errors and long user text.

Uses an isolated local demo. Invalid form submissions cannot save records.
Long-name variants modify only the browser DOM; real workflow stress fixtures
supply long titles and notification messages. No archive/user/work is changed.
"""
import json
import os
from pathlib import Path
import re
import shutil
from urllib.parse import quote, urlparse

from playwright.sync_api import sync_playwright
from browser_ui_v14 import GEOMETRY as BASE_GEOMETRY

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18107').rstrip('/')
if urlparse(BASE).hostname not in ('localhost', '127.0.0.1'):
    raise SystemExit('Use only the isolated local demo.')
OUT = ROOT / 'work' / 'global-ui-v15'
SHOTS = ROOT / 'docs' / 'screenshots-v1.5' / 'ui'
REPORT = ROOT / 'work' / 'browser-ui-v15.json'
PASSWORD = os.environ.get('BROWSER_DEMO_PASSWORD', 'Demo-Archive-2027!')
LONG_QUERY = 'исследование' * 16
WIDTHS = [(1440,1050),(1024,900),(768,1000),(390,844),(320,844)]
EXTRA_ACCOUNTS = json.loads((ROOT/'work/v15stress/accounts.json').read_text())
ACCOUNT_EMAILS = {role:role+'@example.test' for role in ['curator','student','moderator']}
ACCOUNT_EMAILS.update({role:details['email'] for role,details in EXTRA_ACCOUNTS.items()})
TEXT_GEOMETRY = r"""() => {
  const issues=[], metrics={textNodes:0};
  const main=document.querySelector('main');
  const scrollAncestor=e=>{for(let p=e;p&&p!==main;p=p.parentElement){let s=getComputedStyle(p);if(/auto|scroll/.test(s.overflowX)&&p.scrollWidth>p.clientWidth+1)return true;}return false;};
  const walker=document.createTreeWalker(main,NodeFilter.SHOW_TEXT);
  for(let node;node=walker.nextNode();){
    if(!node.textContent.trim())continue;
    const parent=node.parentElement;
    if(!parent||parent.closest('script,style,option,textarea,.sr-only,.document-widget,.document-readonly-widget'))continue;
    const style=getComputedStyle(parent);
    if(style.display==='none'||style.visibility==='hidden'||!parent.getClientRects().length||scrollAncestor(parent))continue;
    const range=document.createRange();range.selectNodeContents(node);
    let rects=[...range.getClientRects()].filter(r=>r.width>0&&r.height>0);
    if(!rects.length)continue;
    metrics.textNodes++;
    const sample=node.textContent.trim().slice(0,70);
    for(const r of rects){
      if(r.left < -1||r.right>innerWidth+1){issues.push('Text outside viewport: '+sample);break;}
    }
    const panel=parent.closest('.card,.notice,.message,.search-toolbar');
    if(panel && !parent.closest('legend,summary')){
      const box=panel.getBoundingClientRect(), ps=getComputedStyle(panel);
      const left=box.left+parseFloat(ps.borderLeftWidth||0)+Math.min(parseFloat(ps.paddingLeft||0),8);
      const right=box.right-parseFloat(ps.borderRightWidth||0)-Math.min(parseFloat(ps.paddingRight||0),8);
      if(rects.some(r=>r.left<left-1||r.right>right+1))issues.push('Text escapes panel inset: '+sample);
    }
  }
  for(const form of main.querySelectorAll('form')){
    if(form.querySelector(':scope > ul:not(.errorlist)'))issues.push('Help list escaped its field group');
    for(const group of form.querySelectorAll('.field')){
      const error=group.querySelector(':scope > .errorlist');
      if(error&&error.id){const input=group.querySelector('input:not([type=hidden]),select,textarea');if(input&&!(input.getAttribute('aria-describedby')||'').split(' ').includes(error.id))issues.push('Field error is not associated with control');}
      if(getComputedStyle(group.parentElement).display==='grid'&&parseFloat(getComputedStyle(group).marginTop)>0)issues.push('Field adds extra margin to grid gap');
    }
  }
  for(const title of main.querySelectorAll('.work-row h2,.work-card h3,.notification-work-title')){
    const line=parseFloat(getComputedStyle(title).lineHeight),r=title.getBoundingClientRect();
    if(r.height>line*3+1)issues.push('Work summary title exceeds three lines');
    const link=title.querySelector('a')||title;if(link.getAttribute('title')!==link.textContent.trim())issues.push('Work summary lost its complete title');
  }
  return {issues:[...new Set(issues)],metrics};
}"""


def run():
    OUT.mkdir(parents=True,exist_ok=True); SHOTS.mkdir(parents=True,exist_ok=True)
    report={'base_url':BASE,'checks':[],'failures':[],'javascript_errors':[],'screenshots':[]}
    def save():REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        contexts={role:browser.new_context(viewport={'width':1440,'height':1050}) for role in ['guest',*ACCOUNT_EMAILS]}
        pages={role:context.new_page() for role,context in contexts.items()}
        for role,page in pages.items():
            page.set_default_timeout(15000)
            page.on('pageerror',lambda error,role=role:report['javascript_errors'].append({'role':role,'error':str(error)}))
        def go(page,path):
            response=page.goto(BASE+path,wait_until='networkidle')
            assert response and response.status==200,(path,response.status if response else None)
            page.evaluate('document.fonts.ready')
        def login(role):
            page=pages[role];go(page,'/accounts/login/');page.locator('#id_username').fill(ACCOUNT_EMAILS[role]);page.locator('#id_password').fill(PASSWORD);page.locator('main button[type=submit]').click()
            assert '/accounts/login/' not in page.url
            if role!='curator':
                go(page,'/accounts/divisions/')
                options=page.locator('#id_division option').evaluate_all('(els)=>els.filter(e=>e.value).map(e=>({value:e.value,text:e.textContent}))')
                page.locator('#id_division').select_option(next(x['value'] for x in options if 'гуманитар' in x['text'].lower()))
                page.get_by_role('button',name='Открыть раздел',exact=True).click()
        def check(role,name,path,width,variant=None,shot=False):
            page=pages[role];entry={'role':role,'page':name,'path':path,'width':width,'variant':variant or 'real page'}
            try:
                go(page,path)
                for details in page.locator('main details').all():details.evaluate('(e)=>e.open=true')
                if variant=='long moderator name':page.locator('.notice strong').first.evaluate('(e)=>e.textContent="Екатерина".repeat(24).slice(0,200)')
                if variant=='long account data':
                    page.locator('main h1').first.evaluate('(e)=>e.textContent="Александра Александровна ".repeat(8).slice(0,199)')
                    page.locator('main .page-heading .muted').first.evaluate('(e)=>e.textContent="school-researcher-".repeat(10)+"@example.test · Ученик"')
                if variant=='server validation':
                    form=page.locator('main form').first
                    form.evaluate('(e)=>{e.noValidate=true;for(const f of e.querySelectorAll("input:not([type=hidden]):not([type=checkbox]):not([type=radio]),textarea"))f.value="";}')
                    if page.locator('#id_email').count():page.locator('#id_email').fill('invalid-address')
                    if page.locator('#id_code').count():page.locator('#id_code').fill('INVALID-V15-DO-NOT-CREATE')
                    form.locator('button[type=submit]').first.click()
                    page.wait_for_load_state('networkidle')
                    assert page.locator('.errorlist').count(), 'Expected bound server errors from invalid input'
                page.evaluate('document.activeElement?.blur();window.scrollTo(0,0)')
                a=page.evaluate(BASE_GEOMETRY);b=page.evaluate(TEXT_GEOMETRY)
                entry['issues']=list(dict.fromkeys(a['issues']+b['issues']));entry['metrics']={**a['metrics'],**b['metrics']}
                # Form labels can be correctly aligned even when two real rows wrap.
                if entry['issues']:
                    report['failures'].append(entry)
                    page.screenshot(path=str(OUT/f'failure-{role}-{name}-{width}.png'),full_page=True)
                if shot:
                    filename=f'{role}-{name}-{width}.png';page.screenshot(path=str(SHOTS/filename),full_page=True,animations='disabled');entry['screenshot']=str((SHOTS/filename).relative_to(ROOT));report['screenshots'].append(entry['screenshot'])
                print('FAIL' if entry['issues'] else 'PASS',role,width,name,entry['issues'],flush=True)
            except Exception as error:
                entry['issues']=[str(error)];report['failures'].append(entry);print('FAIL',role,width,name,str(error),flush=True)
            report['checks'].append(entry);save()
        try:
            for role in ACCOUNT_EMAILS:login(role)
            guest=pages['guest'];curator=pages['curator']
            go(guest,'/');division_path=guest.locator('.desktop-nav .header-division-link').first.get_attribute('href');division_id=division_path.rstrip('/').split('/')[-1]
            go(curator,'/accounts/users/');user_paths={}
            for role in ['student','moderator']:
                row=curator.locator('tbody tr').filter(has_text=role+'@example.test');user_paths[role]=row.first.locator('td a').first.get_attribute('href')
            go(curator,'/manage/classification/?division='+division_id)
            links=curator.locator('main a[href]').evaluate_all('(els)=>els.map(e=>e.getAttribute("href"))')
            categories=[s for s in links if re.fullmatch(r'/manage/classification/section/\d+/',s)]
            topics=[s for s in links if re.fullmatch(r'/manage/classification/topic/\d+/',s)]
            routes={
                'guest':[('home','/'),('catalog','/catalog/'),('catalog-empty','/catalog/?q=unmatched-v15-ui'),('catalog-long-query','/catalog/?q='+quote(LONG_QUERY)),('division',division_path),('about','/about/'),('login','/accounts/login/'),('register-choice','/accounts/register/'),('register-student','/accounts/register/student/'),('register-moderator','/accounts/register/moderator/')],
                'curator':[('dashboard','/research/'),('dashboard-long-query','/research/?q='+quote(LONG_QUERY)),('profile','/accounts/profile/'),('users','/accounts/users/'),('users-long-query','/accounts/users/?q='+quote(LONG_QUERY)),('settings','/manage/settings/'),('organization','/manage/settings/organization/'),('divisions','/manage/settings/divisions/'),('division-new','/manage/settings/divisions/new/'),('division-edit','/manage/settings/divisions/'+division_id+'/'),('division-delete','/manage/settings/divisions/'+division_id+'/delete/'),('classification','/manage/classification/?division='+division_id),('category-new','/manage/classification/section/new/?division='+division_id),('topic-new','/manage/classification/topic/new/?division='+division_id),('user-student',user_paths['student']),('user-moderator',user_paths['moderator']),('user-active-confirm',user_paths['student']+'active/confirm/')],
                'student':[('dashboard','/research/'),('dashboard-long-query','/research/?q='+quote(LONG_QUERY)),('profile','/accounts/profile/'),('password','/accounts/password/'),('chooser','/accounts/divisions/'),('join','/accounts/divisions/join/'),('notifications','/research/notifications/')],
                'moderator':[('dashboard','/research/'),('dashboard-long-query','/research/?q='+quote(LONG_QUERY)),('profile','/accounts/profile/'),('password','/accounts/password/'),('chooser','/accounts/divisions/'),('join','/accounts/divisions/join/')],
            }
            for role,details in EXTRA_ACCOUNTS.items():
                routes['curator'].append(('user-'+role,details['detail']))
            routes['pending_moderator']=[('application-status','/accounts/dashboard/'),('profile','/accounts/profile/'),('chooser','/accounts/divisions/')]
            routes['empty_student']=[('dashboard','/research/'),('profile','/accounts/profile/'),('notifications-empty','/research/notifications/'),('chooser','/accounts/divisions/')]
            routes['empty_moderator']=[('dashboard','/research/'),('profile','/accounts/profile/'),('chooser','/accounts/divisions/')]
            routes['pending_student']=[('dashboard','/research/'),('profile','/accounts/profile/'),('notifications-empty','/research/notifications/')]
            if categories:
                category=categories[0];routes['curator'] += [('category-edit',category),('category-delete',category+'delete/'),('topics-bulk',category+'topics/')]
            if topics:routes['curator'] += [('topic-edit',topics[0]),('topic-delete',topics[0]+'delete/')]
            shots={('student','dashboard'),('student','notifications'),('moderator','dashboard'),('curator','users'),('curator','user-student'),('curator','classification'),('guest','register-choice'),('pending_moderator','application-status'),('empty_student','dashboard'),('pending_student','dashboard')}
            for role,paths in routes.items():
                for width,height in WIDTHS:
                    pages[role].set_viewport_size({'width':width,'height':height})
                    for name,path in paths:check(role,name,path,width,shot=(role,name) in shots and width in [1440,320])
            for width,height in [(768,1000),(320,844)]:
                for page in pages.values():page.set_viewport_size({'width':width,'height':height})
                check('student','moderator-long-name','/research/',width,'long moderator name',shot=width==320)
                check('curator','account-long-data',user_paths['student'],width,'long account data',shot=width==320)
                for role,name,path in [('guest','register-errors','/accounts/register/student/'),('guest','moderator-register-errors','/accounts/register/moderator/'),('guest','login-errors','/accounts/login/'),('student','profile-errors','/accounts/profile/'),('student','password-errors','/accounts/password/'),('student','join-errors','/accounts/divisions/join/'),('moderator','profile-errors','/accounts/profile/'),('curator','organization-errors','/manage/settings/organization/'),('curator','category-errors','/manage/classification/section/new/?division='+division_id),('curator','topic-errors','/manage/classification/topic/new/?division='+division_id),('curator','division-errors','/manage/settings/divisions/new/')]:
                    check(role,name,path,width,'server validation',shot=width==320 and name in ['profile-errors','register-errors'])
            assert not report['failures'],f'{len(report["failures"])} checks failed; see {REPORT}'
            assert not report['javascript_errors'],report['javascript_errors']
            report['status']='passed'
        finally:
            save();browser.close()
    print('PASS',len(report['checks']),'real/stress page states; no JS errors',flush=True)

if __name__=='__main__':run()
