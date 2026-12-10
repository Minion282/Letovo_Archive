"""Browser checks for popularity, guest sign-in, and reactions across roles.

Run against an isolated server initialized with seed_demo. Report files are
written under work/, never into the source download or user media.
"""
import json, os, time
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parent.parent
BASE=os.environ.get('IVR_BASE_URL', 'http://127.0.0.1:18127').rstrip('/')
if urlparse(BASE).hostname not in ('localhost','127.0.0.1'): raise SystemExit('Run only against an isolated local demo.')
OUT=Path(os.environ.get('IVR_LIKES_REPORT_DIR', str(ROOT/'work'/'likes-browser-v17')))
PASSWORD=os.environ.get('IVR_DEMO_PASSWORD', 'Demo-Archive-2027!')
OUT.mkdir(parents=True, exist_ok=True)
report={'checks':[], 'errors':[]}

def check(label, **data):
    report['checks'].append({'check':label, **data})
    print(label, flush=True)

def login(page,email,next_path='/catalog/'):
    page.goto(BASE+'/accounts/login/?next='+next_path)
    page.locator('[name=username]').fill(email)
    page.locator('[name=password]').fill(PASSWORD)
    page.locator('main form button[type=submit]').click()
    page.wait_for_load_state('networkidle')
    assert '/accounts/login/' not in page.url, page.locator('main').inner_text()

def counts(page):
    return [int(value) for value in page.locator('.work-card [data-like-count]').all_text_contents()]

def overflow(page):
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_BINARY', '/usr/bin/chromium'), headless=True, args=['--no-sandbox'])
    guest=browser.new_context(viewport={'width':1365,'height':950})
    page=guest.new_page()
    page.on('pageerror',lambda error:report['errors'].append(str(error)))
    page.goto(BASE+'/catalog/')
    first=page.locator('.work-card [data-work-likes]').first
    work_id=first.get_attribute('data-work-id')
    first.locator('summary').click()
    expect(first.get_by_text('Войдите, чтобы поставить лайк.')).to_be_visible()
    login_link=first.get_by_role('link', name='Войти', exact=True)
    assert '?next=' in login_link.get_attribute('href')
    reader_link=first.get_by_role('link',name='Зарегистрироваться как читатель')
    assert '/accounts/register/reader/' in reader_link.get_attribute('href')
    overflow(page)
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=str(OUT/'guest-offer-desktop.png'), full_page=True)
    check('guest_count_and_auth_offer', work=work_id)
    page.set_viewport_size({'width':390,'height':844})
    page.goto(BASE+'/catalog/')
    page.locator('.work-card summary').first.click()
    overflow(page)
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=str(OUT/'guest-offer-mobile.png'), full_page=True)
    check('guest_mobile_no_overflow')
    guest.close()

    for role,email in [('student','student@example.test'),('moderator','moderator@example.test'),('curator','curator@example.test')]:
        context=browser.new_context(viewport={'width':1365,'height':950})
        page=context.new_page()
        page.on('pageerror',lambda error:report['errors'].append(str(error)))
        login(page,email)
        page.goto(BASE+f'/research/public/{work_id}/')
        widget=page.locator('[data-work-likes]')
        button=widget.locator('button')
        initial_liked=button.get_attribute('aria-pressed')=='true'
        initial_count=int(widget.locator('[data-like-count]').inner_text())
        with page.expect_response(lambda response:'/like/' in response.url) as response:
            button.click()
        payload=response.value.json()
        assert response.value.status==200, payload
        expect(button).to_have_attribute('aria-pressed',str(not initial_liked).lower())
        expected_count=initial_count+(-1 if initial_liked else 1)
        expect(widget.locator('[data-like-count]')).to_have_text(str(expected_count))
        page.reload()
        expect(widget.locator('button')).to_have_attribute('aria-pressed',str(not initial_liked).lower())
        page.goto(BASE+'/catalog/')
        matching=page.locator(f'[data-work-id="{work_id}"]')
        expect(matching.locator('[data-like-count]')).to_have_text(str(expected_count))
        expect(matching.locator('button')).to_have_attribute('aria-pressed',str(not initial_liked).lower())
        with page.expect_response(lambda response:'/like/' in response.url):
            matching.locator('button').click()
        expect(matching.locator('[data-like-count]')).to_have_text(str(initial_count))
        if matching.get_attribute('data-liked') != 'true':
            with page.expect_response(lambda response:'/like/' in response.url):
                matching.locator('button').click()
        page.select_option('[name=sort]', 'likes_asc')
        page.get_by_role('button',name='Найти работы').click()
        assert counts(page)==sorted(counts(page))
        page.select_option('[name=sort]', 'likes_desc')
        page.get_by_role('button',name='Найти работы').click()
        assert counts(page)==sorted(counts(page),reverse=True)
        overflow(page)
        page.evaluate("window.scrollTo(0,0)")
        page.screenshot(path=str(OUT/(role+'-catalog.png')), full_page=True)
        target_after_sort=page.locator(f'[data-work-id="{work_id}"]')
        if not initial_liked:
            with page.expect_response(lambda response:'/like/' in response.url):
                target_after_sort.locator('button').click()
        check(role+'_like_unlike_persistence_and_card_detail_count', count=initial_count)
        # On network failure no optimistic counter or state is displayed.
        target=page.locator(f'[data-work-id="{work_id}"]')
        state=target.get_attribute('data-liked')
        before=target.locator('[data-like-count]').inner_text()
        page.route('**/like/', lambda route:route.abort())
        target.locator('button').click()
        expect(target.locator('.work-like-message')).to_contain_text('Связь прервалась')
        assert target.get_attribute('data-liked')==state
        assert target.locator('[data-like-count]').inner_text()==before
        page.unroute('**/like/')
        check(role+'_network_error_keeps_count')
        page.goto(BASE+'/research/?view=all')
        if '/accounts/divisions/' in page.url:
            choices=page.locator('select[name=division] option').evaluate_all('(els)=>els.map(el=>el.value).filter(Boolean)')
            page.locator('select[name=division]').select_option(choices[0])
            page.get_by_role('button',name='Открыть раздел').click()
            page.goto(BASE+'/research/?view=all')
        expect(page.locator('select[name=sort]')).to_have_count(1)
        for row in page.locator('.work-row').all():
            public=row.locator('.status-published').count()>0
            assert row.locator('[data-work-likes] button').count()==(1 if public else 0)
            assert row.locator('[data-like-count]').count()==1
        overflow(page)
        page.evaluate("window.scrollTo(0,0)")
        page.screenshot(path=str(OUT/(role+'-cabinet.png')), full_page=True)
        check(role+'_cabinet_counts_and_private_no_action')
        context.close()

    context=browser.new_context(viewport={'width':390,'height':844})
    page=context.new_page()
    page.goto(BASE+f'/research/public/{work_id}/')
    page.locator('[data-work-likes] summary').click()
    page.get_by_role('link',name='Зарегистрироваться как читатель').click()
    expect(page.locator('input[name=archive_code]')).to_have_count(0)
    stamp=str(int(time.time()))
    page.locator('[name=full_name]').fill('Вымышленный Читатель лайков')
    page.locator('[name=email]').fill('qa-likes-reader-'+stamp+'@example.test')
    page.locator('[name=password1]').fill(PASSWORD)
    page.locator('[name=password2]').fill(PASSWORD)
    page.get_by_role('button',name='Зарегистрироваться',exact=True).click()
    page.wait_for_load_state('networkidle')
    assert page.url.endswith(f'/research/public/{work_id}/'), page.locator('main').inner_text()
    widget=page.locator('[data-work-likes]')
    before=int(widget.locator('[data-like-count]').inner_text())
    with page.expect_response(lambda response:'/like/' in response.url) as response:
        widget.locator('button').click()
    assert response.value.status==200,response.value.text()
    expect(widget.locator('[data-like-count]')).to_have_text(str(before+1))
    page.reload()
    expect(widget.locator('button')).to_have_attribute('aria-pressed','true')
    overflow(page)
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=str(OUT/'reader-like-mobile.png'),full_page=True)
    with page.expect_response(lambda response:'/like/' in response.url):
        widget.locator('button').click()
    expect(widget.locator('[data-like-count]')).to_have_text(str(before))
    check('reader_signup_safe_return_like_unlike_mobile',work=work_id)
    page.goto(BASE+'/research/')
    assert page.url==BASE+'/',page.url
    check('reader_no_research_cabinet')
    page.goto(BASE+f'/research/public/{work_id}/')
    widget=page.locator('[data-work-likes]')
    before=widget.locator('[data-like-count]').inner_text()
    context.clear_cookies(name='sessionid')
    with page.expect_response(lambda response:'/like/' in response.url) as response:
        widget.locator('button').click()
    assert response.value.status==401
    expect(widget.locator('.work-like-message a')).to_have_text('Войти')
    assert widget.locator('[data-like-count]').inner_text()==before
    check('expired_session_offers_login_without_changing_count')
    context.close()
    browser.close()
assert not report['errors'], report['errors']
(OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps({'checks':len(report['checks']),'js_errors':report['errors']},ensure_ascii=False))
