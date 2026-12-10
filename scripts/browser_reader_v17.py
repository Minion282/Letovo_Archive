"""QA only: creates synthetic accounts; signup → like → same-account enrollment.

Run against a dedicated test archive with readable division codes, never production.
Optional: IVR_QA_ENV, IVR_BASE_URL, IVR_PROOF_DIR, IVR_BROWSER_EXECUTABLE.
"""
import json, os, shlex, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
env_file=Path(os.environ.get('IVR_QA_ENV', ROOT/'work/qa-v17.env'))
for line in env_file.read_text().splitlines():
    if line.strip() and not line.startswith('#') and '=' in line:
        key,value=line.split('=',1); parsed=shlex.split(value); os.environ[key]=parsed[0] if parsed else ''
os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings')
BASE=os.environ.get('IVR_BASE_URL','http://127.0.0.1:18127').rstrip('/')
if urlparse(BASE).hostname not in {'localhost','127.0.0.1','::1'}:
    raise SystemExit('Browser QA may only target a local test server.')
if os.environ.get('POSTGRES_HOST','127.0.0.1') not in {'localhost','127.0.0.1','::1'}:
    raise SystemExit('Browser QA may only use a local test database.')
import django
django.setup()
from accounts.models import Membership, User
from archive.models import Division, Section, Topic
from research.models import Work, WorkLike
from playwright.sync_api import sync_playwright, expect
from django.db import close_old_connections
def db(action):
    def run():
        close_old_connections()
        try: return action()
        finally: close_old_connections()
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(run).result()
OUT=Path(os.environ.get('IVR_PROOF_DIR',ROOT/'work/reader-connect-v17'));OUT.mkdir(parents=True,exist_ok=True)
division=Division.objects.filter(is_active=True,is_deleted=False,registration_open=True).first()
code=division.get_registration_code();assert code
category=Section.objects.filter(division=division,is_active=True,is_deleted=False).first()
topic=Topic.objects.filter(section=category,is_active=True,is_deleted=False).first() if division.uses_topics and category else None
work=Work.objects.filter(status='PUBLISHED',published_version__section__is_active=True,division__is_active=True).first();assert work
public_path=f'/research/public/{work.pk}/'
report={'checks':[],'errors':[]}
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.environ.get('IVR_BROWSER_EXECUTABLE','/usr/bin/chromium'),headless=True,args=['--no-sandbox'])
    for role,width,height in [('student',1440,1050),('moderator',390,844)]:
        context=browser.new_context(viewport={'width':width,'height':height})
        page=context.new_page();page.on('pageerror',lambda e:report['errors'].append(str(e)))
        page.goto(BASE+public_path)
        widget=page.locator('[data-work-likes]');widget.locator('summary').click()
        widget.get_by_role('link',name='Зарегистрироваться как читатель').click()
        assert page.locator('[name=archive_code]').count()==0
        email=f'qa-connect-{role}-{int(time.time()*1000)}@example.test'
        for name,value in [('full_name','Вымышленный Читатель'),('email',email),('password1','Demo-Archive-2027!'),('password2','Demo-Archive-2027!')]:
            page.locator('[name='+name+']').fill(value)
        page.get_by_role('button',name='Зарегистрироваться',exact=True).click();page.wait_for_load_state('networkidle')
        assert page.url==BASE+public_path,page.url
        reader=db(lambda:User.objects.get(email=email));assert reader.role=='READER'
        user_id=reader.pk;original_password=reader.password
        assert not db(lambda:Membership.objects.filter(user=reader).exists())
        widget=page.locator('[data-work-likes]')
        with page.expect_response(lambda r:'/like/' in r.url) as response:widget.locator('button').click()
        assert response.value.status==200
        like_pk=db(lambda:WorkLike.objects.get(user=reader,work=work).pk)
        page.goto(BASE+'/accounts/profile/')
        expect(page.get_by_role('heading',name='Аккаунт читателя')).to_be_visible()
        for route in ['/accounts/dashboard/','/research/','/accounts/divisions/','/accounts/divisions/join/','/research/notifications/']:
            assert page.locator(f'a[href="{route}"]').count()==0,route
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        page.screenshot(path=str(OUT/(role+'-reader-profile.png')),full_page=True)
        page.get_by_role('link',name='Подключиться к архиву',exact=True).click()
        if role=='student':page.get_by_role('link',name='Подключиться как ученик',exact=True).click()
        else:page.get_by_role('link',name='Подать заявку модератора',exact=True).click()
        page.locator('[name=archive_code]').fill(code)
        if role=='student':
            page.locator('[name=school_class]').fill('11Б')
            page.locator('[name=archive_code]').blur()
            page.wait_for_timeout(500)
            if category:
                page.locator('select[name=planned_section]').select_option(str(category.pk),force=True)
            if topic:
                page.locator('select[name=planned_topic]').select_option(str(topic.pk),force=True)
        page.get_by_role('button',name='Подключиться к разделу' if role=='student' else 'Отправить заявку',exact=True).click()
        page.wait_for_load_state('networkidle')
        db(reader.refresh_from_db)
        assert (reader.pk,reader.password,reader.role)==(user_id,original_password,role.upper())
        membership=db(lambda:Membership.objects.get(user=reader))
        assert membership.division_id==division.pk
        assert db(lambda:WorkLike.objects.filter(pk=like_pk,user=reader,work=work).exists())
        if role=='student':
            assert membership.planned_section_id==getattr(category,'pk',None)
            assert membership.planned_topic_id==getattr(topic,'pk',None)
            assert page.url==BASE+'/research/',page.url
        else:
            assert membership.moderator_status=='PENDING'
            expect(page.get_by_text('Куратор ещё рассматривает вашу заявку')).to_be_visible()
            assert page.request.get(BASE+f'/research/{work.pk}/decision/').status==404
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        page.screenshot(path=str(OUT/(role+'-after-connect.png')),full_page=True)
        assert page.request.get(BASE+'/accounts/register/connect/').status==403
        page.goto(BASE+public_path)
        expect(page.locator('[data-work-likes] button')).to_have_attribute('aria-pressed','true')
        with page.expect_response(lambda r:'/like/' in r.url) as response:page.locator('[data-work-likes] button').click()
        assert response.value.status==200
        assert not db(lambda:WorkLike.objects.filter(pk=like_pk).exists())
        page.reload();expect(page.locator('[data-work-likes] button')).to_have_attribute('aria-pressed','false')
        report['checks'].append({'role':role,'same_account':True,'like_preserved_and_removable':True,'repeat_denied':True,'pending_moderator_cannot_review':role=='moderator','viewport':width})
        context.close()
    browser.close()
assert not report['errors'],report['errors']
(OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps(report,ensure_ascii=False))
