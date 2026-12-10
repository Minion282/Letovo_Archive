"""Full-audit regressions on an explicitly isolated local seed_demo instance.

Creates fictional works and reviews. It temporarily disables the common card
photo requirement and restores it before exiting. Run browser suites in order.
"""
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:8008').rstrip('/')
PASSWORD = os.environ.get('BROWSER_DEMO_PASSWORD', 'Demo-Archive-2027!')
if urlsplit(BASE).hostname not in ('localhost', '127.0.0.1') or os.environ.get('IVR_QA_ALLOW_FIXTURES') != '1':
    raise SystemExit('Use an isolated local demo and set IVR_QA_ALLOW_FIXTURES=1.')
OUT = ROOT / 'work' / 'contract-v188'
OUT.mkdir(parents=True, exist_ok=True)
report = {'checks': [], 'javascript_errors': []}


def record(text):
    report['checks'].append(text)
    (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('PASS', text, flush=True)


with sync_playwright() as engine:
    browser = engine.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium'), headless=True, args=['--no-sandbox'])
    contexts = {role: browser.new_context(viewport={'width': 1440, 'height': 1000}, java_script_enabled=role != 'plain') for role in ('guest', 'student', 'moderator', 'curator', 'plain')}
    pages = {role: context.new_page() for role, context in contexts.items()}
    for page in pages.values():
        page.set_default_timeout(20000)
        page.on('pageerror', lambda error: report['javascript_errors'].append(str(error)))
    guest, student, moderator, curator, plain = pages.values()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    policy = None

    def go(page, path):
        response = page.goto(BASE + path)
        assert response.status == 200, (path, response.status)

    def save(page, label):
        button = page.get_by_role('button', name=label, exact=True)
        if page == plain:
            button.press('Enter')
        else:
            button.click()
        expect(page.locator('.errorlist')).to_have_count(0)
        expect(page.locator('.message.error')).to_have_count(0)

    def login(page, role):
        go(page, '/accounts/login/')
        page.locator('#id_username').fill(role + '@example.test')
        page.locator('#id_password').fill(PASSWORD)
        save(page, 'Войти')
        assert '/accounts/login/' not in page.url
        if role != 'curator':
            go(page, '/accounts/divisions/')
            select = page.locator('#id_division')
            if select.count():
                options = select.locator('option').evaluate_all('(ns)=>ns.filter(n=>n.value).map(n=>({id:n.value,name:n.textContent}))')
                select.select_option(next(item['id'] for item in options if 'гуманитар' in item['name'].lower()))
                save(page, 'Открыть раздел')

    def ready(page):
        page.wait_for_function('!!document.querySelector("[data-document-widget]")?.documentEditor')

    def prepare(page, suffix, kind='RESEARCH'):
        go(page, '/research/new/')
        if page != plain:
            ready(page)
        page.locator('#id_title').fill('Проверка 1.8.8 ' + suffix + ' ' + stamp)
        page.locator('#id_abstract').fill('Вымышленная работа для проверки исправлений полного аудита.')
        page.locator('#id_keywords').fill('проверка, архив')
        page.locator('#id_kind').select_option(kind)
        options = page.locator('#id_section option').evaluate_all('(ns)=>ns.filter(n=>n.value).map(n=>n.value)')
        page.locator('#id_section').select_option(options[0])

    def draft_path(page):
        save(page, 'Сохранить черновик')
        page.wait_for_url(re.compile(r'/research/[0-9a-f-]{36}/$'))
        assert re.search(r'/research/[0-9a-f-]{36}/$', page.url), page.url
        return page.url.removeprefix(BASE)

    def submit(page, path):
        go(page, path + 'submit/')
        page.locator('#id_confirm').check()
        save(page, 'Подтвердить отправку')

    def decide(path, action, comment='Проверка полного цикла.'):
        moderator.locator('#id_action').select_option(action)
        moderator.locator('#id_comment').fill(comment)
        moderator.locator('#id_confirm').check()
        save(moderator, 'Подтвердить решение')

    def visible_heading(selector):
        return student.locator(selector + ' h3').evaluate('n=>{const r=n.getBoundingClientRect(),p=n.closest(".document-sidebar").getBoundingClientRect();return r.bottom>Math.max(p.top,0)&&r.top<Math.min(p.bottom,innerHeight)}')

    try:
        # Delayed results must not restore a plan for a cleared/changed code.
        go(guest, '/accounts/register/student/')
        held = []
        guest.route('**/accounts/registration-plan/', lambda route: held.append(route))
        code = guest.locator('[data-plan-code]')
        result = {'categories': [{'id': 9001, 'name': 'Категория А'}, {'id': 9002, 'name': 'Категория Б'}], 'topics': [], 'uses_topics': False}
        code.fill('contract-first'); code.blur()
        expect(guest.locator('[data-plan-message]')).to_contain_text('Проверяем')
        guest.wait_for_timeout(100)
        code.fill(''); code.blur()
        held[0].fulfill(status=200, content_type='application/json', body=json.dumps(result))
        expect(guest.locator('[data-plan-section]')).not_to_be_visible()
        expect(guest.locator('[data-plan-message]')).to_contain_text('Введите код')
        record('C004: delayed code response is ignored after clearing the code')
        code.fill('contract-second'); code.blur(); guest.wait_for_timeout(100)
        code.fill('contract-third')
        held[1].fulfill(status=200, content_type='application/json', body=json.dumps(result))
        expect(guest.locator('[data-plan-section]')).not_to_be_visible()
        code.blur(); guest.wait_for_timeout(100)
        held[2].fulfill(status=200, content_type='application/json', body=json.dumps(result))
        expect(guest.locator('[data-plan-section]')).to_be_visible()
        record('C004: changing a code invalidates its plan and the new response still works')

        for role in ('student', 'moderator', 'curator'):
            login(pages[role], role)
        login(plain, 'student')
        go(curator, '/manage/settings/organization/')
        policy = curator.locator('#id_allow_card_images').is_checked()
        curator.locator('#id_allow_card_images').uncheck()
        save(curator, 'Сохранить архив')

        # Real returned comments remain operable after changing the work type.
        prepare(student, 'замечания')
        prose = student.locator('.document-prose')
        prose.click(); prose.press_sequentially('Исходный фрагмент исследования.'); prose.press('Enter')
        picture = OUT / 'picture.png'
        Image.new('RGB', (300, 220), (20, 50, 130)).save(picture)
        student.locator('[data-document-image-input]').set_input_files(str(picture))
        expect(prose.locator('img.document-image')).to_have_count(1)
        student.locator('[data-document-image-close]').click()
        path = draft_path(student)
        submit(student, path)
        go(moderator, path + 'decision/'); ready(moderator)
        review = moderator.locator('.document-prose')
        for index in range(2):
            review.click(); review.press('Control+Home'); review.press('Control+Shift+ArrowRight')
            moderator.locator('[data-document-add-comment]').click()
            moderator.locator('[data-document-comment-input]').fill('Подробное замечание к фрагменту. ' * 55 + str(index))
            moderator.locator('[data-document-comment-save]').click()
        decide(path, 'CHANGES_REQUESTED')
        go(student, path + 'edit/'); ready(student)
        rail = student.locator('.document-sidebar')
        image = student.locator('.document-prose img.document-image')
        image.scroll_into_view_if_needed(); rail.evaluate('n=>{n.scrollTop=n.scrollHeight}')
        assert rail.evaluate('n=>n.scrollTop') > 100
        image.click()
        assert visible_heading('[data-document-image-description]')
        record('C005: image properties are visible after scrolling long comments')
        student.locator('[data-document-image-close]').click()
        rail.evaluate('n=>{n.scrollTop=n.scrollHeight}')
        student.locator('[data-document-command="table"]').click()
        assert visible_heading('[data-document-table-inspector]')
        record('C005: table properties are visible in the same comment column')
        student.locator('#id_kind').select_option('MATERIAL')
        expect(student.locator('.document-prose')).not_to_be_visible()
        expect(student.locator('.document-resolve input:visible')).to_have_count(2)
        student.locator('.document-resolve input:visible').first.click()
        expect(student.locator('.document-resolve input:visible')).to_have_count(1)
        draft_path(student)
        go(student, path)
        expect(student.locator('#remaining-review-comments')).to_contain_text('осталось 1')
        record('C006: Material has no text editor; unresolved comments remain visible and block resubmission')
        go(student, path + 'edit/'); ready(student)
        student.locator('.document-resolve input:visible').first.click()
        expect(student.locator('.document-resolve input:visible')).to_have_count(0)
        student.locator('#id_main_file').set_input_files(str(ROOT / 'demo/fictional-research.pdf'))
        draft_path(student); submit(student, path)
        go(moderator, path + 'decision/'); decide(path, 'APPROVED')
        public = '/research/public/' + path.strip('/').split('/')[-1] + '/'
        go(guest, public)
        assert guest.request.get(BASE + public + 'download/').status == 200
        expect(guest.locator('.document-prose,[data-document-readonly-content]')).to_have_count(0)
        record('C006: explicit comment confirmations and a file allow publication as Material without losing review history')

        # File validation belongs at submission/publication, not at a return.
        prepare(student, 'смена типа')
        student.locator('.document-prose').click()
        student.locator('.document-prose').press_sequentially('Исследовательский текст без основного файла.')
        path = draft_path(student); submit(student, path)
        go(moderator, path + 'decision/'); ready(moderator)
        moderator.locator('#id_review_kind').select_option('MATERIAL')
        decide(path, 'CHANGES_REQUESTED', 'Добавьте файл материала.')
        go(student, path + 'edit/'); ready(student)
        expect(student.locator('#id_kind')).to_have_value('MATERIAL')
        expect(student.locator('#id_main_file')).to_be_visible()
        expect(student.locator('.document-prose')).not_to_be_visible()
        record('C002: moderator returns text-only Research as Material; the author can upload its file')

        # The plain form legitimately stores a truly empty document. The JS
        # editor normalizes it to a paragraph without changing the old version.
        prepare(plain, 'первый абзац', 'MATERIAL')
        path = draft_path(plain)
        go(plain, path + 'edit/')
        plain.locator('#id_main_file').set_input_files(str(ROOT / 'demo/fictional-research.pdf'))
        draft_path(plain); submit(plain, path)
        go(moderator, path + 'decision/'); ready(moderator)
        initial = json.loads(moderator.locator('#research-document-initial').text_content())
        assert initial['body']['content'] == []
        moderator.locator('#id_review_kind').select_option('RESEARCH')
        moderator.locator('.document-prose').click()
        moderator.locator('.document-prose').press('A')
        proposal = 'Исследовательский вопрос, источники и метод.'
        moderator.locator('[data-document-suggestion-input]').fill(proposal)
        moderator.locator('[data-document-suggestion-save]').click()
        decide(path, 'CHANGES_REQUESTED', 'Добавьте вводный абзац исследования.')
        go(student, path + 'edit/'); ready(student)
        student.locator('[data-document-accept-suggestion]').click()
        expect(student.locator('.document-prose')).to_contain_text(proposal)
        draft_path(student); submit(student, path)
        go(moderator, path + 'decision/'); decide(path, 'APPROVED')
        public = '/research/public/' + path.strip('/').split('/')[-1] + '/'
        go(guest, public)
        expect(guest.locator('[data-document-readonly-content]')).to_contain_text(proposal)
        record('C007: first-paragraph proposal for an empty file-only work is accepted, saved and published as Research')
        assert not report['javascript_errors'], report['javascript_errors']
        report['status'] = 'passed'
    except Exception as error:
        report['status'] = 'failed'; report['error'] = str(error)
        raise
    finally:
        if policy is not None:
            go(curator, '/manage/settings/organization/')
            curator.locator('#id_allow_card_images').set_checked(policy)
            save(curator, 'Сохранить архив')
        (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        browser.close()
print(json.dumps({'checks': len(report['checks']), 'status': report['status'], 'javascript_errors': report['javascript_errors']}))
