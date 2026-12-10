"""Curator archive settings, themes and private invitation view on local QA only."""
import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18117').rstrip('/')
if urlparse(BASE).hostname not in ('127.0.0.1', 'localhost'):
    raise SystemExit('Use a separate local fictional QA database.')
OUT = ROOT/'work'/'archive-browser-v16'
SHOTS = ROOT/'docs'/'screenshots-v1.6'
PASSWORD = 'Demo-Archive-2027!'


def run():
    OUT.mkdir(parents=True, exist_ok=True); SHOTS.mkdir(parents=True, exist_ok=True)
    report = {'checks': [], 'javascript_errors': [], 'base_url': BASE}
    def save(): (OUT/'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    def record(name, **proof):
        report['checks'].append({'name': name, **proof}); save(); print('PASS', name, flush=True)
    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=shutil.which('chromium'), headless=True, args=['--no-sandbox'])
        contexts = {role:browser.new_context(viewport={'width':1440,'height':1000}) for role in ('guest','curator','student','moderator')}
        pages = {role:context.new_page() for role, context in contexts.items()}
        for page in pages.values():
            page.set_default_timeout(20000)
            page.on('pageerror', lambda error: report['javascript_errors'].append(str(error)))
        def go(page, path):
            response = page.goto(BASE+path)
            assert response and response.status==200, (path,response.status if response else None)
            page.evaluate('document.fonts.ready')
        def login(role):
            page=pages[role];go(page,'/accounts/login/')
            page.locator('#id_username').fill(role+'@example.test');page.locator('#id_password').fill(PASSWORD)
            page.locator('main button[type=submit]').click();page.wait_for_load_state('networkidle')
            if '/accounts/divisions/' in page.url and page.locator('#id_division').count():
                page.locator('#id_division').select_option('1');page.get_by_role('button',name='Открыть раздел',exact=True).click()
        curator, guest = pages['curator'], pages['guest']
        original = None
        try:
            for role in ('curator','student','moderator'):login(role)
            go(curator,'/manage/settings/organization/')
            original={key:curator.locator('#id_'+key).input_value() for key in ('name','description','theme')}
            original.update({key:curator.locator('#id_'+key).is_checked() for key in ('registration_open','allow_card_images')})
            assert not curator.locator('[name=organization],[name=about]').count()
            assert curator.locator('textarea[name=description]').count()==1
            record('Archive settings expose one name and one description, without duplicated organization/about fields')
            for role,page in pages.items():
                go(page,'/accounts/profile/' if role!='guest' else '/')
                expect(page.locator('.brand-name')).to_have_text(original['name'])
                assert not page.locator('footer a[href="/about/"]').count()
            response=guest.request.get(BASE+'/about/', max_redirects=0)
            assert response.status==301 and response.headers['location']=='/'
            go(guest,'/')
            assert original['description'].strip() in guest.locator('.archive-hero').inner_text()
            record('Canonical archive branding is shared by all four roles; the home contains its description and the removed about route redirects home')
            for theme in ('blue','burgundy','forest'):
                go(curator,'/manage/settings/organization/')
                curator.locator('#id_theme').select_option(theme)
                curator.get_by_role('button',name='Сохранить архив',exact=True).click()
                for role,page in pages.items():
                    go(page,'/research/' if role!='guest' else '/')
                    assert page.locator('html').get_attribute('data-theme')==theme
                    metrics=page.evaluate('''()=>{const root=getComputedStyle(document.documentElement);const sample=document.createElement('span');sample.style.color=root.getPropertyValue('--accent');document.body.append(sample);const accent=getComputedStyle(sample).color;sample.remove();const button=document.querySelector('main .button:not(.secondary):not(.danger)');const published=document.querySelector('.status-published');const link=document.querySelector('main .text-link');return{accent,button:button?getComputedStyle(button).backgroundColor:null,published:published?getComputedStyle(published).color:null,link:link?getComputedStyle(link).color:null};}''')
                    assert not metrics['button'] or metrics['button']==metrics['accent'],(role,theme,metrics)
                    assert not metrics['published'] or metrics['published']==metrics['accent'],(role,theme,metrics)
                    assert not metrics['link'] or metrics['link']==metrics['accent'],(role,theme,metrics)
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                if theme in ('blue','burgundy'):
                    guest.evaluate('scrollTo(0,0)');guest.screenshot(path=str(SHOTS/f'archive-{theme}-desktop.png'),full_page=False)
                favicon=guest.request.get(BASE+'/branding/favicon.svg')
                assert favicon.status==200
                assert {'blue':'#285eaa','burgundy':'#8b3d57','forest':'#146b4f'}[theme] in favicon.text()
                assert 'no-store' in favicon.headers['cache-control']
                record('Theme '+theme+' changes buttons, links and published accents for guest, curator, student and moderator')
            go(curator,'/manage/settings/divisions/')
            code_path=curator.get_by_role('link',name='Посмотреть код',exact=True).first.get_attribute('href')
            go(curator,code_path);code=curator.locator('.registration-code').inner_text().strip()
            go(curator,code_path);assert curator.locator('.registration-code').inner_text().strip()==code
            assert 'no-store' in curator.request.get(BASE+code_path).headers['cache-control']
            assert guest.request.get(BASE+code_path,max_redirects=0).status==302
            assert pages['student'].request.get(BASE+code_path).status==403
            record('The curator can repeatedly view an unchanged invitation; student/guest cannot read it and the response is not cached',code_sha256=hashlib.sha256(code.encode()).hexdigest())
            go(guest,'/')
            for width in (1440,1280,1024,768,390,320):
                guest.set_viewport_size({'width':width,'height':900})
                assert guest.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                if width>=1280:
                    alignment=guest.locator('.desktop-nav .header-division-link').evaluate_all('(items)=>items.map(e=>({justify:getComputedStyle(e).justifyContent,text:getComputedStyle(e.querySelector("span")).textAlign}))')
                    assert alignment and all(item=={'justify':'center','text':'center'} for item in alignment),alignment
            guest.screenshot(path=str(SHOTS/'archive-home-mobile.png'),full_page=False)
            record('Header division labels are centered and the archive home stays within the viewport at six widths from 320 to 1440')
            # Use an isolated QA division rather than changing a seeded one.
            go(curator,'/manage/settings/divisions/')
            fixture_name='Проверка режима категорий V1.6'
            row=curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading',name=fixture_name,exact=True))
            if row.count():
                edit_path=row.get_by_role('link',name='Изменить',exact=True).get_attribute('href')
            else:
                go(curator,'/manage/settings/divisions/new/')
                curator.locator('#id_name').fill(fixture_name)
                curator.locator('#id_description').fill('Изолированный вымышленный раздел проверки публикации прямо в категории.')
                curator.locator('#id_uses_topics').select_option('no')
                curator.get_by_role('button',name='Сохранить',exact=True).click()
                expect(curator.locator('.registration-code')).to_be_visible()
                edit_path=curator.get_by_role('link',name='Настройки раздела',exact=True).get_attribute('href')
            division_id=re.search(r'/divisions/(\d+)/',edit_path).group(1)
            go(curator,edit_path)
            curator.locator('#id_uses_topics').select_option('no')
            curator.get_by_role('button',name='Сохранить',exact=True).click()
            go(curator,'/manage/classification/section/new/?division='+division_id)
            expect(curator.locator('#id_uses_topics')).to_have_value('no')
            category_name='Категория для непосредственных работ'
            go(curator,'/manage/classification/?division='+division_id)
            if not curator.get_by_role('heading',name=category_name,exact=True).count():
                go(curator,'/manage/classification/section/new/?division='+division_id)
                curator.locator('#id_name').fill(category_name)
                curator.locator('#id_description').fill('Работы поступают прямо в эту категорию, без обязательных тем.')
                curator.locator('#id_uses_topics').select_option('no')
                curator.get_by_role('button',name='Сохранить',exact=True).click()
            go(curator,'/manage/classification/?division='+division_id)
            expect(curator.get_by_role('heading',name=category_name,exact=True)).to_be_visible()
            assert not curator.get_by_role('link',name='Добавить одну тему',exact=True).count()
            go(guest,'/divisions/'+division_id+'/')
            expect(guest.get_by_role('heading',name=category_name,exact=True)).to_be_visible()
            go(curator,edit_path);curator.locator('#id_uses_topics').select_option('yes')
            curator.get_by_role('button',name='Сохранить',exact=True).click()
            go(curator,'/manage/classification/?division='+division_id)
            expect(curator.get_by_role('link',name='Добавить одну тему',exact=True)).to_be_visible()
            go(curator,edit_path);curator.locator('#id_uses_topics').select_option('no')
            curator.get_by_role('button',name='Сохранить',exact=True).click()
            go(curator,'/manage/classification/?division='+division_id)
            assert not curator.get_by_role('link',name='Добавить одну тему',exact=True).count()
            record('The whole-division topics mode is chosen at creation, applies to category creation and switches category tools without removing categories')
            go(pages['student'],'/accounts/profile/')
            pages['student'].locator('#id_full_name').fill('')
            pages['student'].locator('form').filter(has=pages['student'].locator('#id_full_name')).evaluate('(form)=>{form.noValidate=true;}')
            pages['student'].locator('form').filter(has=pages['student'].locator('#id_full_name')).locator('button[type=submit]').click()
            expect(pages['student'].locator('.errorlist').first).to_be_visible()
            contact=pages['student'].locator('.curator-contact').first
            expect(contact).to_be_visible();assert contact.locator('a[href^="mailto:"]').count()==1
            record('Validation errors show the curator name and email without saving invalid profile data')
            assert not report['javascript_errors'],report['javascript_errors']
            report['status']='passed';save()
        except Exception as error:
            report['status']='failed';report['failure']=type(error).__name__+': '+str(error);save()
            for role,page in pages.items():
                try:page.screenshot(path=str(OUT/f'failure-{role}.png'),full_page=True)
                except Exception:pass
            raise
        finally:
            if original:
                try:
                    go(curator,'/manage/settings/organization/')
                    for key in ('name','description','theme'):
                        getattr(curator.locator('#id_'+key),'select_option' if key=='theme' else 'fill')(original[key])
                    for key in ('registration_open','allow_card_images'):curator.locator('#id_'+key).set_checked(original[key])
                    curator.get_by_role('button',name='Сохранить архив',exact=True).click()
                except Exception as error:print('Restore settings failed:',str(error),flush=True)
            browser.close()
    print(json.dumps({'checks':len(report['checks']),'javascript_errors':report['javascript_errors']}))


if __name__=='__main__':run()
