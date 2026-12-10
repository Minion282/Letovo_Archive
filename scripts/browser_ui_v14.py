"""Read-only multi-role layout audit on an isolated, fictional local demo.

The audit visits real pages at desktop and mobile widths. It checks horizontal
containment, sibling overlap, table column alignment, label/control proximity,
header clearance and form geometry; it does not assert particular CSS pixels.
It creates no archive records or research. Login creates ordinary demo sessions.
"""
import json
import os
import re
import shutil
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18097').rstrip('/')
OUT = ROOT / 'docs' / 'screenshots-v1.4' / 'ui'
REPORT = ROOT / 'work' / 'browser-ui-v14.json'
PASSWORD = os.environ.get('BROWSER_DEMO_PASSWORD', 'Demo-Archive-2027!')
if urlparse(BASE).hostname not in ('127.0.0.1', 'localhost'):
    raise SystemExit('Use an isolated local fictional demo instance.')

GEOMETRY = r"""() => {
  const issues = [], metrics = {};
  const visible = e => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const name = e => (e.id ? '#'+e.id : e.tagName.toLowerCase()+'.'+String(e.className).replace(/\s+/g,'.')).slice(0,140);
  const scrollAncestor = e => {
    for (let p=e.parentElement;p && p!==document.body;p=p.parentElement) {
      const s=getComputedStyle(p);
      if (/(auto|scroll)/.test(s.overflowX) && p.scrollWidth>p.clientWidth+1) return true;
    }
    return false;
  };
  metrics.viewport = innerWidth;
  metrics.documentWidth = document.documentElement.scrollWidth;
  if (metrics.documentWidth > innerWidth + 1) issues.push('Document overflows viewport');
  const main = document.querySelector('main'), header = document.querySelector('.site-header');
  const title = main?.querySelector('h1');
  if (title && visible(title) && header) {
    const t=title.getBoundingClientRect(), h=header.getBoundingClientRect();
    metrics.headerHeight=h.height; metrics.titleGap=t.top-h.bottom;
    if (t.top<h.bottom-1) issues.push('Main title is covered by the header');
    if (t.top-h.bottom>innerHeight*.4) issues.push('Excessive empty space before the main title');
  }
  for (const e of main?.querySelectorAll('.card, .page-heading, input:not([type=hidden]),select,textarea,button,.button') || []) {
    if (!visible(e) || scrollAncestor(e)) continue;
    const r=e.getBoundingClientRect();
    if (r.left < -1 || r.right > innerWidth+1) issues.push('Outside viewport: '+name(e));
  }
  for (const group of main?.querySelectorAll('.heading-with-actions,.actions,.dashboard-actions,.search-controls,.catalog-primary,.field-grid,.taxonomy-heading,.reorder-controls,.topic-row') || []) {
    if (!visible(group)) continue;
    const children=[...group.children].filter(visible);
    for(let i=0;i<children.length;i++) for(let j=i+1;j<children.length;j++) {
      const a=children[i].getBoundingClientRect(), b=children[j].getBoundingClientRect();
      if(Math.min(a.right,b.right)-Math.max(a.left,b.left)>2 && Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>2)
        issues.push('Overlapping sibling controls: '+name(group)+' / '+name(children[i])+' / '+name(children[j]));
    }
  }
  for (const label of main?.querySelectorAll('label[for]') || []) {
    const input=document.getElementById(label.htmlFor);
    if (!input || !visible(input) || !visible(label) || label.contains(input)) continue;
    const a=label.getBoundingClientRect(), b=input.getBoundingClientRect();
    const line=parseFloat(getComputedStyle(label).lineHeight)||24;
    if (['checkbox','radio'].includes(input.type)) {
      if (Math.abs(a.top-b.top)>line) issues.push('Checkbox separated from its label: '+name(input));
    } else if (input.type!=='file') {
      if (b.top<a.bottom-1 && !(b.left>a.right || b.right<a.left)) issues.push('Label overlaps control: '+name(input));
      // A shared toolbar label can precede a division chooser and then the
      // search field on mobile. Measure that labeled group as a whole.
      const controls=input.closest('.search-controls');
      const fieldTop=controls && label.nextElementSibling===controls ? controls.getBoundingClientRect().top : b.top;
      if (fieldTop-a.bottom>line*2) issues.push('Excessive gap after label: '+name(input));
    }
  }
  for (const table of main?.querySelectorAll('table') || []) {
    if (!visible(table)) continue;
    const headings=table.querySelectorAll('thead tr:first-child th'), cells=table.querySelectorAll('tbody tr:first-child td');
    if(headings.length && headings.length===cells.length)
      headings.forEach((h,i)=>{const a=h.getBoundingClientRect(),b=cells[i].getBoundingClientRect(); if(Math.abs(a.left-b.left)>2||Math.abs(a.right-b.right)>2) issues.push('Table header does not align with its column');});
  }
  const pageHeading=main?.querySelector('.page-heading');
  // Navigation, filters, notices and metrics are real content, so measure the
  // next visible sibling instead of jumping over them to a later work card.
  let firstPanel=pageHeading?.nextElementSibling;
  while(firstPanel&&!visible(firstPanel)) firstPanel=firstPanel.nextElementSibling;
  if(pageHeading&&firstPanel&&!pageHeading.contains(firstPanel)) {
    const gap=firstPanel.getBoundingClientRect().top-pageHeading.getBoundingClientRect().bottom;
    metrics.headingPanelGap=gap;
    if(gap>innerHeight*.25) issues.push('Excessive gap between page heading and first panel');
  }
  return {issues:[...new Set(issues)],metrics};
}"""


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    report = {'base_url': BASE, 'checks': [], 'skipped': [], 'javascript_errors': [], 'failures': []}

    def save():
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    with sync_playwright() as engine:
        options = {'headless': True, 'args': ['--no-sandbox']}
        executable = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
        if executable:
            options['executable_path'] = executable
        browser = engine.chromium.launch(**options)
        contexts = {role: browser.new_context(viewport={'width':1440, 'height':1050}) for role in ['guest','curator','student','moderator']}
        pages = {role: context.new_page() for role,context in contexts.items()}
        for role, page in pages.items():
            page.set_default_timeout(15000)
            page.on('pageerror', lambda error, role=role: report['javascript_errors'].append({'role':role,'error':str(error)}))

        def go(page, path):
            response = page.goto(BASE + path, wait_until='networkidle')
            assert response and response.status == 200, (path, response.status if response else None)
            page.evaluate('document.fonts.ready')

        def login(role):
            page = pages[role]
            go(page, '/accounts/login/')
            page.locator('#id_username').fill(role+'@example.test')
            page.locator('#id_password').fill(PASSWORD)
            page.locator('main button[type=submit]').click()
            assert '/accounts/login/' not in page.url
            if role != 'curator':
                go(page, '/accounts/divisions/')
                options = page.locator('#id_division option').evaluate_all('(items)=>items.filter(x=>x.value).map(x=>({value:x.value,label:x.textContent}))')
                assert options, 'The fictional demo has no division for '+role
                option = next((x for x in options if 'гуманитар' in x['label'].lower()), options[0])
                page.locator('#id_division').select_option(option['value'])
                page.get_by_role('button', name='Открыть раздел', exact=True).click()

        try:
            for role in ['curator','student','moderator']:
                login(role)
            guest, curator, student, moderator = [pages[x] for x in ['guest','curator','student','moderator']]
            go(guest, '/')
            division_path = guest.locator('.desktop-nav .header-division-link').first.get_attribute('href')
            division_id = division_path.rstrip('/').split('/')[-1]
            go(guest, '/catalog/')
            public_paths = guest.locator('main a[href*="/research/public/"]').evaluate_all('(items)=>[...new Set(items.map(x=>x.getAttribute("href")))]')
            go(curator, '/accounts/users/')
            user_paths = {}
            for role in ['student','moderator']:
                row = curator.locator('tbody tr').filter(has_text=role+'@example.test')
                if row.count():
                    user_paths[role] = row.first.locator('td a').first.get_attribute('href')
            go(curator, '/manage/classification/?division='+division_id)
            category_paths = [x for x in curator.locator('main a[href]').evaluate_all('(items)=>items.map(x=>x.getAttribute("href"))') if re.fullmatch(r'/manage/classification/section/\d+/', x)]
            topic_paths = [x for x in curator.locator('main a[href]').evaluate_all('(items)=>items.map(x=>x.getAttribute("href"))') if re.fullmatch(r'/manage/classification/topic/\d+/', x)]
            go(student, '/research/')
            own_paths = student.locator('.work-row a[href]').evaluate_all('(items)=>[...new Set(items.map(x=>x.getAttribute("href")))]')
            draft_rows = student.locator('.work-row').filter(has=student.locator('.status-draft'))
            draft_path = draft_rows.first.locator('a[href]').first.get_attribute('href') if draft_rows.count() else None
            go(moderator, '/research/')
            pending_paths = moderator.locator('.work-row a[href]').evaluate_all('(items)=>[...new Set(items.map(x=>x.getAttribute("href")))]')
            routes = {
                'guest': [('home','/'), ('catalog','/catalog/'), ('catalog-empty','/catalog/?q=unmatched-v14-ui-audit'), ('division',division_path), ('about','/about/'), ('login','/accounts/login/'), ('register-choice','/accounts/register/'), ('register-student','/accounts/register/student/'), ('register-moderator','/accounts/register/moderator/')],
                'curator': [('dashboard','/research/'), ('profile','/accounts/profile/'), ('users','/accounts/users/'), ('users-empty','/accounts/users/?q=unmatched-v14-ui-audit'), ('settings','/manage/settings/'), ('organization','/manage/settings/organization/'), ('divisions','/manage/settings/divisions/'), ('division-new','/manage/settings/divisions/new/'), ('division-edit','/manage/settings/divisions/'+division_id+'/'), ('classification','/manage/classification/?division='+division_id), ('category-new','/manage/classification/section/new/?division='+division_id), ('topic-new','/manage/classification/topic/new/?division='+division_id)],
                'student': [('dashboard','/research/'), ('profile','/accounts/profile/'), ('password','/accounts/password/'), ('chooser','/accounts/divisions/'), ('join','/accounts/divisions/join/'), ('new-research','/research/new/'), ('notifications','/research/notifications/')],
                'moderator': [('dashboard','/research/'), ('profile','/accounts/profile/'), ('chooser','/accounts/divisions/')],
            }
            if public_paths:
                routes['guest'].append(('publication',public_paths[0]))
            for role,path in user_paths.items():
                routes['curator'].append(('user-'+role,path))
            if category_paths:
                category_id = category_paths[0].rstrip('/').split('/')[-1]
                routes['curator'].extend([('category-edit',category_paths[0]),('topics-bulk','/manage/classification/section/'+category_id+'/topics/'),('category-delete','/manage/classification/section/'+category_id+'/delete/')])
            if topic_paths:
                routes['curator'].append(('topic-edit',topic_paths[0]))
            if own_paths:
                routes['student'].append(('work-detail',own_paths[0]))
            if draft_path:
                routes['student'].extend([('work-edit',draft_path+'edit/'),('work-submit',draft_path+'submit/')])
            else:
                report['skipped'].append('No existing student draft for edit/submit; new-research is still audited.')
            if pending_paths:
                routes['moderator'].extend([('work-detail',pending_paths[0]),('decision',pending_paths[0]+'decision/')])
            else:
                report['skipped'].append('No pending work in the demo moderator queue for a decision-page visit.')

            for role, role_routes in routes.items():
                page = pages[role]
                for width, height, size in [(1440,1050,'desktop'), (390,844,'mobile')]:
                    page.set_viewport_size({'width':width,'height':height})
                    for name,path in role_routes:
                        check = {'role':role,'page':name,'path':path,'width':width}
                        try:
                            go(page, path)
                            if name in ['catalog','classification']:
                                for details in page.locator('main details').all():
                                    details.evaluate('(element)=>element.open=true')
                            page.evaluate('document.activeElement?.blur();window.scrollTo(0,0)')
                            result = page.evaluate(GEOMETRY)
                            check.update(result)
                            screenshot = role+'-'+name+'-'+size+'.png'
                            page.screenshot(path=str(OUT/screenshot), full_page=False, animations='disabled')
                            check['screenshot'] = str(OUT.relative_to(ROOT)/screenshot)
                            if result['issues']:
                                report['failures'].append(check)
                            print(('PASS' if not result['issues'] else 'FAIL'), role, size, name, '; '.join(result['issues']), flush=True)
                        except Exception as error:
                            check['issues'] = [str(error)]
                            report['failures'].append(check)
                            print('FAIL', role, size, name, str(error), flush=True)
                        report['checks'].append(check)
                        save()
            assert not report['failures'], f'{len(report["failures"])} pages failed layout checks; see {REPORT}'
            assert not report['javascript_errors'], report['javascript_errors']
        finally:
            save()
            browser.close()
    print('PASS', len(report['checks']), 'real page layouts; report:', REPORT, flush=True)


if __name__ == '__main__':
    run()
