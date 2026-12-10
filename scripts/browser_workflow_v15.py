"""Run the V1.5 moderation workflow against an isolated, seeded local instance.

BROWSER_BASE_URL=http://127.0.0.1:18107 python scripts/browser_workflow_v15.py
Only fictional QA categories, topics and one uniquely titled work are created.
The script does not delete or modify seeded users, settings or research.
"""
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get('BROWSER_BASE_URL', 'http://127.0.0.1:18107').rstrip('/')
if urlparse(BASE).hostname not in ('localhost', '127.0.0.1'):
    raise SystemExit('Проверка разрешена только на отдельном локальном демонстрационном экземпляре.')
OUT = ROOT / 'work'
ASSETS = OUT / 'workflow-v15-assets'
SHOTS = ROOT / 'docs' / 'screenshots-v1.5'
REPORT = OUT / 'browser-workflow-v15.json'
PASSWORD = os.environ.get('BROWSER_DEMO_PASSWORD', 'Demo-Archive-2027!')
RUN_ID = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
TITLE = ('Проверка рабочего процесса 1.5 — ' + RUN_ID + ' ' + 'ДлинныйФрагментНазванияБезПробелов' * 8)[:255]
REVIEW_TITLE = ('Уточнённое название модератора — ' + RUN_ID + ' ' + 'ПроверкаДлинногоНазвания' * 12)[:255]
PUBLIC_TITLE = ('Проверенное исследование школьной среды — ' + RUN_ID + ' ' + 'НазваниеДляПроверкиПубликации' * 12)[:255]
CATEGORY = 'Категория приёмки 1.5 — ' + RUN_ID
TOPICS = ['Исходная тема ' + RUN_ID, 'Тема после проверки ' + RUN_ID, 'Тема публикации ' + RUN_ID]
PARAGRAPHS = ['Исходный авторский текст о школьной среде сохраняется во всех версиях.', 'Метод включает только вымышленные наблюдения и не описывает реальную школу.']
LONG_TOKEN = 'ФрагментЗамечанияБезПробелов' * 8
NOTES = [('Уточните формулировку фрагмента перед повторной отправкой. '+LONG_TOKEN+'\n') * 3, ('Проверьте связь текста, цитаты и изображения с исследовательским вопросом. https://example.test/review/'+LONG_TOKEN+'\n') * 3]
GENERAL = ('Исправлены название и тема. Выполните оба замечания, уточните способ наблюдения и ограничения вымышленных данных.\n\n' * 5) + 'Источник: https://example.test/' + LONG_TOKEN
ABSTRACT = ('Вымышленное исследование для проверки исправления названия и темы модератором, обязательного выполнения замечаний и неизменности исходной версии.\n\n' * 4)
PUBLIC_AUTHOR = ('Вымышленный участник ' + 'ДлинноеСоставноеИмяАвтора' * 12)[:200]



def sha256(content):
    return hashlib.sha256(content).hexdigest()


def run():
    from PIL import Image
    ASSETS.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    image_path = ASSETS / ('workflow-image-' + RUN_ID + '.png')
    Image.new('RGB', (360, 180), (184, 216, 201)).save(image_path, format='PNG')
    attachment = ROOT / 'demo' / 'fictional-research.pdf'
    assert attachment.is_file(), 'The fictional PDF fixture is missing'
    report = {'run_id': RUN_ID, 'base_url': BASE, 'passed': [], 'javascript_errors': [], 'proof': {}, 'screenshots': []}

    def write_report():
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    def record(message, **proof):
        report['passed'].append(message)
        report['proof'].update(proof)
        write_report()
        print('PASS', message, flush=True)

    def shot(page, name):
        path = SHOTS / ('workflow-' + name + '.png')
        page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=str(path), full_page=True)
        report['screenshots'].append(str(path.relative_to(ROOT)))
        write_report()

    with sync_playwright() as engine:
        options = {'headless': True, 'args': ['--no-sandbox']}
        executable = os.environ.get('CHROMIUM_PATH') or shutil.which('chromium') or shutil.which('chromium-browser')
        if executable:
            options['executable_path'] = executable
        browser = engine.chromium.launch(**options)
        contexts = {role: browser.new_context(viewport={'width': 1440, 'height': 1100}) for role in ('curator', 'student', 'moderator', 'guest')}
        pages = {role: context.new_page() for role, context in contexts.items()}
        curator, student, moderator, guest = (pages[role] for role in ('curator', 'student', 'moderator', 'guest'))
        probe = contexts['student'].new_page()
        for page in [*pages.values(), probe]:
            page.set_default_timeout(20000)
            page.on('pageerror', lambda error: report['javascript_errors'].append(str(error)))
            page.on('dialog', lambda dialog: dialog.accept())

        def go(page, path):
            response = page.goto(BASE + path)
            assert response and response.status == 200, (path, response.status if response else None)

        def assert_no_errors(page):
            assert page.locator('.errorlist').count() == 0, page.locator('.errorlist').all_text_contents()
            assert page.locator('.message.error').count() == 0, page.locator('.message.error').all_text_contents()

        def click_submit(page, text):
            page.get_by_role('button', name=text, exact=True).click()
            assert_no_errors(page)

        def login(page, role):
            go(page, '/accounts/login/')
            page.locator('#id_username').fill(role + '@example.test')
            page.locator('#id_password').fill(PASSWORD)
            page.locator('main button[type=submit]').click()
            go(page, '/accounts/divisions/')
            selector = page.locator('#id_division')
            if selector.count():
                choices = selector.locator('option').evaluate_all('(nodes)=>nodes.filter(n=>n.value).map(n=>({value:n.value,label:n.textContent}))')
                chosen = next((choice for choice in choices if 'гуманитар' in choice['label'].lower()), choices[0] if choices else None)
                assert chosen, 'The demonstration role has no division'
                selector.select_option(chosen['value'])
                click_submit(page, 'Открыть раздел')
                return chosen['value']
            return None

        def ready(page):
            page.wait_for_function('Boolean(document.querySelector("[data-document-widget]")?.documentEditor?.editor)')
            expect(page.locator('[data-document-error]')).not_to_be_visible()

        def state(page):
            return page.locator('[data-document-widget]').evaluate('(root)=>root.documentEditor.getState()')

        def wait_saved(page):
            page.wait_for_function('''()=>{
                const value=document.querySelector('[data-document-status]')?.textContent.toLowerCase()||'';
                return value.includes('сохранено')&&!value.includes('не сохранено')&&!value.includes('несохран');
            }''', timeout=30000)
            expect(page.locator('[data-document-error]')).not_to_be_visible()

        def history():
            go(probe, work_path)
            versions = []
            for item in probe.locator('main details.history-item').all():
                summary = item.locator('summary').inner_text()
                match = re.search(r'Версия\s+(\d+)', summary)
                assert match, summary
                body = item.locator('[data-document-readonly-content]').first
                metadata = item.locator('.metadata .eyebrow').first
                download = item.locator('a[href$="/download/"]').first
                versions.append({
                    'number': int(match.group(1)), 'summary': summary,
                    'body_html': body.inner_html() if body.count() else '',
                    'metadata': metadata.text_content() if metadata.count() else '',
                    'download': download.get_attribute('href') if download.count() else None,
                })
            return {'versions': sorted(versions, key=lambda entry: entry['number']), 'events': probe.locator('main article.history-item').count()}

        def counts(snapshot):
            return {'versions': len(snapshot['versions']), 'events': snapshot['events']}

        def add_note(page, kind, text, expected_count):
            prose = page.locator('.document-prose')
            if kind == 'image':
                prose.locator('img.document-image').first.click()
            elif kind == 'mixed':
                prose.click()
                prose.press('Control+a')
            else:
                # A real reviewer moves focus from metadata controls into the
                # document before selecting. A synthetic DOM range while an
                # input is still focused is immediately restored to that input
                # by Chromium, which does not represent a user text selection.
                prose.click()
                prose.evaluate('''(element)=>{
                    const walker=document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
                    let text=walker.nextNode(); while(text&&!text.textContent.trim()) text=walker.nextNode();
                    const range=document.createRange(); range.setStart(text,0); range.setEnd(text,Math.min(28,text.textContent.length));
                    const selection=window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
                    document.dispatchEvent(new Event('selectionchange'));
                }''')
            expect(page.locator('[data-document-add-comment]')).to_be_enabled()
            page.locator('[data-document-add-comment]').click()
            page.locator('[data-document-comment-input]').fill(text)
            page.locator('[data-document-comment-save]').click()
            expect(page.locator('[data-comment-card]')).to_have_count(expected_count)

        def resolve_first(page):
            card = page.locator('[data-comment-card]').filter(has=page.locator('input[type=checkbox]')).first
            identity = card.get_attribute('data-comment-card')
            # Resolving removes this card immediately. check() re-resolves the
            # locator to verify its checked state and can click the next card;
            # verify the intended card disappearing instead.
            card.locator('input[type=checkbox]').click()
            expect(page.locator('[data-comment-card="' + identity + '"]')).to_have_count(0)

        def resolve_all(page):
            while page.locator('[data-comment-card] input[type=checkbox]').count():
                resolve_first(page)
            assert all(note['resolved'] for note in state(page)['comments'])
            wait_saved(page)

        def paper_width(page, selector, label):
            element = page.locator(selector).first
            metrics = element.evaluate('''(element)=>{
                const rect=element.getBoundingClientRect(), content=element.querySelector('.document-prose')||element;
                const contentRect=content.getBoundingClientRect(), style=getComputedStyle(content);
                return {width:rect.width,x:rect.x,inner:contentRect.width-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)-parseFloat(style.borderLeftWidth)-parseFloat(style.borderRightWidth)};
            }''')
            assert abs(metrics['width'] - 760) <= 2, (label, metrics)
            assert abs(metrics['inner'] - 660) <= 2, (label, metrics)
            report['proof'].setdefault('paper_geometry', {})[label] = metrics
            return metrics

        def stress_layout(page, label, *, expand_history=False):
            for width in (1440, 768, 390, 320):
                page.set_viewport_size({'width': width, 'height': 1000 if width > 390 else 844})
                if expand_history:
                    page.locator('details.history-item').evaluate_all('(els)=>els.forEach(e=>e.open=true)')
                page.evaluate('window.scrollTo(0,0)')
                page.evaluate('document.fonts.ready')
                issues = page.evaluate(r'''() => {
                    const issues=[];
                    if(document.documentElement.scrollWidth>innerWidth+1)issues.push('Page overflows viewport');
                    const main=document.querySelector('main');
                    const walker=document.createTreeWalker(main,NodeFilter.SHOW_TEXT);
                    let text;
                    while((text=walker.nextNode())){
                        if(!text.textContent.trim()||text.parentElement.closest('script,style,noscript,select,option,textarea,input'))continue;
                        const element=text.parentElement;
                        const boundary=element.closest('.document-comment-text,.document-comment-quote,.document-prose,.document-readonly,.prose,.notice,summary,h1,h2,h3,label,.helptext,.metadata,.card');
                        if(!boundary||!boundary.getClientRects().length)continue;
                        const bounds=boundary.getBoundingClientRect();
                        const style=getComputedStyle(boundary);
                        if(style.visibility==='hidden'||style.display==='none')continue;
                        const inset=boundary.matches('.document-prose,.document-readonly') ? parseFloat(style.paddingLeft)||0 : 0;
                        // pre-wrap may hang a trailing space beyond the line
                        // box. Measure visible words so that invisible spaces
                        // do not turn a valid wrapped heading into a failure.
                        for(const word of text.textContent.matchAll(/\S+/g)){
                            const range=document.createRange();
                            range.setStart(text,word.index);range.setEnd(text,word.index+word[0].length);
                            for(const rect of range.getClientRects()){
                                if(!rect.width||!rect.height)continue;
                                if(rect.left<bounds.left+inset-2||rect.right>bounds.right-inset+2){
                                    issues.push('Text escapes '+boundary.tagName+'.'+boundary.className+': '+word[0].slice(0,72));break;
                                }
                            }
                        }
                    }
                    return [...new Set(issues)];
                }''')
                report['proof'].setdefault('stress_layout', []).append({'page': label, 'width': width, 'issues': issues})
                write_report()
                assert not issues, (label, width, issues)
                if width in (1440,320):
                    shot(page, label+'-'+str(width))
            page.set_viewport_size({'width':1440,'height':1100})

        def verify_blocked(remaining, name):
            before = history()
            go(student, work_path + 'submit/')
            button = student.get_by_role('button', name='Подтвердить отправку', exact=True)
            expect(button).to_be_disabled()
            assert str(remaining) in student.locator('main').inner_text()
            data = {
                'csrfmiddlewaretoken': student.locator('main input[name=csrfmiddlewaretoken]').first.input_value(),
                'expected_revision': student.locator('#id_expected_revision').input_value(),
                'confirm': 'on',
            }
            response = student.request.post(BASE + work_path + 'submit/', form=data)
            assert response.status == 200, response.status
            assert 'Перед отправкой отметьте выполненными все замечания к фрагментам.' in response.text()
            assert f'Осталось: {remaining}.' in response.text()
            after = history()
            assert before == after, (counts(before), counts(after))
            report['proof'].setdefault('blocked_submissions', []).append({'case': name, 'remaining': remaining, 'http_status': response.status, 'before': counts(before), 'after': counts(after)})
            shot(student, name)
            return before

        try:
            division_id = login(curator, 'curator')
            assert division_id, 'The curator division selector is required for this isolated demo'
            login(student, 'student')
            login(moderator, 'moderator')
            go(curator, '/manage/classification/section/new/?division=' + division_id)
            curator.locator('#id_division').select_option(division_id)
            curator.locator('#id_name').fill(CATEGORY)
            curator.locator('#id_description').fill('Вымышленная категория одного браузерного сценария V1.5; исходные учебные категории не изменяются.')
            curator.locator('#id_topics').fill('\n'.join(topic + ' | Вымышленная тема для проверки сохранения версий и решения модератора.' for topic in TOPICS))
            curator.locator('#id_is_active').check()
            click_submit(curator, 'Сохранить')
            query = parse_qs(urlparse(curator.url).query)
            category_id = query.get('section', [''])[0]
            if not category_id:
                section = curator.locator('.taxonomy-section').filter(has=curator.get_by_role('heading', name=CATEGORY, exact=True))
                category_id = section.get_attribute('id').removeprefix('section-')
            assert category_id.isdecimal()
            report['proof']['category_id'] = category_id

            go(student, '/research/new/')
            ready(student)
            student.locator('#id_title').fill(TITLE)
            student.locator('#id_abstract').fill(ABSTRACT)
            student.locator('#id_use_account_name').uncheck()
            student.locator('#id_public_author').fill(PUBLIC_AUTHOR)
            student.locator('#id_public_author_consent').check()
            student.locator('#id_keywords').fill('школьная среда, приёмка, версии')
            student.locator('#id_section').select_option(category_id)
            expect(student.locator('#id_topic')).to_be_enabled()
            student.locator('#id_topic').select_option(label=TOPICS[0])
            topic_choices = student.locator('#id_topic option').evaluate_all('(nodes)=>nodes.filter(n=>n.value).map(n=>({value:n.value,label:n.textContent}))')
            topic_ids = {choice['label']: choice['value'] for choice in topic_choices}
            assert set(topic_ids) == set(TOPICS), topic_ids
            prose = student.locator('.document-prose')
            prose.click()
            prose.press_sequentially(PARAGRAPHS[0])
            prose.press('Enter')
            prose.press_sequentially(PARAGRAPHS[1])
            prose.press('Enter')
            student.locator('[data-document-format]').select_option('blockquote')
            prose.press_sequentially('Цитата из вымышленного дневника: сравниваем наблюдения и проверяем ограничения метода.')
            prose.press('Enter')
            prose.press('Enter')
            student.locator('[data-document-command=bulletList]').click()
            prose.press_sequentially('Первый неизменяемый пункт исследования.')
            prose.press('Enter')
            prose.press_sequentially('Второй неизменяемый пункт исследования.')
            prose.press('Enter')
            prose.press('Enter')
            prose.press_sequentially('Авторский вывод после списка и изображения.')
            prose.press('Enter')
            student.locator('[data-document-command=image]').click()
            student.locator('[data-document-insert-layout]').select_option('wrap')
            student.locator('[data-document-insert-side]').select_option('left')
            with student.expect_file_chooser() as chosen:
                student.locator('[data-document-image-choose]').click()
            chosen.value.set_files(str(image_path))
            expect(prose.locator('img.document-image')).to_have_count(1)
            expect(student.locator('[data-document-image-description]')).to_be_visible(timeout=3000)
            expect(student.locator('[data-document-image-description]')).to_be_in_viewport(timeout=3000)
            student.locator('[data-document-image-alt]').fill('Вымышленная иллюстрация: изображение и текст сохраняются без перезагрузки.')
            student.locator('[data-document-image-alt]').press('Tab')
            student.locator('[data-document-image-width]').fill('240')
            student.locator('[data-document-image-width]').press('Tab')
            expect(prose.locator('img.document-image')).to_have_attribute('data-image-layout','wrap')
            assert '240' in prose.locator('img.document-image').get_attribute('style')
            report['proof']['image_tools_immediate_without_reload'] = True

            student.wait_for_function('Boolean(document.querySelector("[data-document-widget]")?.dataset.workId)')
            work_id = student.locator('[data-document-widget]').get_attribute('data-work-id')
            work_path = '/research/' + work_id + '/'
            report['proof']['work_id'] = work_id
            wait_saved(student)
            student.locator('#id_main_file').set_input_files(str(attachment))
            click_submit(student, 'Сохранить черновик')
            go(student, work_path + 'edit/')
            ready(student)
            authored = state(student)
            assert authored['comments'] == []
            assert student.locator('.document-prose ul li').count() == 2
            assert student.locator('.document-prose blockquote').count() == 1
            image_url = student.locator('.document-prose img.document-image').first.get_attribute('src')
            original_image = student.request.get(BASE + image_url)
            assert original_image.status == 200
            image_hash = sha256(original_image.body())
            paper_width(student, '[data-document-surface]', 'author_editor')
            shot(student, '01-author-original')
            stress_layout(student,'author-editor')
            go(student, work_path + 'submit/')
            original_html = student.locator('[data-document-readonly-content]').first.inner_html()
            paper_width(student, '[data-document-readonly-content]', 'first_submission')
            student.locator('#id_confirm').check()
            click_submit(student, 'Подтвердить отправку')
            initial = history()
            assert [version['number'] for version in initial['versions']] == [1], initial
            assert initial['versions'][0]['body_html'] == original_html
            assert TITLE in initial['versions'][0]['summary']
            assert TOPICS[0] in initial['versions'][0]['metadata']
            source_download = initial['versions'][0]['download']
            source_file = student.request.get(BASE + source_download)
            assert source_file.status == 200 and source_file.body() == attachment.read_bytes()
            record('A unique fictional work with an inline image, list and PDF is submitted as original version 1', original_body_sha256=sha256(original_html.encode()), original_image_sha256=image_hash, original_file_sha256=sha256(source_file.body()))

            go(moderator, work_path + 'decision/')
            ready(moderator)
            expect(moderator.locator('#id_review_title')).to_have_value(TITLE)
            assert moderator.locator('#id_review_topic').input_value() == topic_ids[TOPICS[0]]
            review_topic_ids = moderator.locator('#id_review_topic option').evaluate_all('(nodes)=>nodes.map(node=>node.value)')
            assert set(review_topic_ids) == {'', *topic_ids.values()}, review_topic_ids
            moderator.locator('#id_review_title').fill(' ')
            moderator.locator('#id_action').select_option('CHANGES_REQUESTED')
            moderator.locator('#id_comment').fill(GENERAL)
            moderator.locator('#id_confirm').check()
            moderator.get_by_role('button', name='Сохранить подтверждённое решение', exact=True).click()
            expect(moderator.locator('.errorlist').first).to_be_visible()
            assert history() == initial
            stress_layout(moderator,'moderator-invalid-title')
            go(moderator,work_path+'decision/')
            ready(moderator)
            moderator.locator('#id_review_title').fill(REVIEW_TITLE)
            moderator.locator('#id_review_topic').select_option(topic_ids[TOPICS[1]])
            title_box = moderator.locator('#id_review_title').bounding_box()
            topic_box = moderator.locator('#id_review_topic').bounding_box()
            assert abs(title_box['x'] - topic_box['x']) <= 2 and abs(title_box['width'] - topic_box['width']) <= 2, (title_box, topic_box)
            paper_width(moderator, '[data-document-surface]', 'moderator_review')
            add_note(moderator, 'text', NOTES[0], 1)
            add_note(moderator, 'mixed', NOTES[1], 2)
            moderator.locator('#id_action').select_option('CHANGES_REQUESTED')
            moderator.locator('#id_comment').fill(GENERAL)
            moderator.locator('#id_confirm').check()
            shot(moderator, '02-moderator-metadata-and-notes')
            stress_layout(moderator,'moderator-review-long-comments')
            click_submit(moderator, 'Сохранить подтверждённое решение')
            returned = history()
            assert [version['number'] for version in returned['versions']] == [1, 2]
            assert returned['versions'][0] == initial['versions'][0]
            assert REVIEW_TITLE in returned['versions'][1]['summary']
            assert TOPICS[1] in returned['versions'][1]['metadata']
            assert returned['versions'][1]['body_html'] == original_html
            go(student, work_path + 'edit/')
            ready(student)
            expect(student.locator('#id_title')).to_have_value(REVIEW_TITLE)
            assert student.locator('#id_topic').input_value() == topic_ids[TOPICS[1]]
            expect(student.locator('[data-comment-card]')).to_have_count(2)
            stress_layout(student,'student-returned-long-comments')
            go(probe,work_path)
            stress_layout(probe,'returned-detail-and-history',expand_history=True)
            record('The moderator changes title/topic only within the current category; version 2 is added and original version 1 stays byte-for-byte unchanged', reviewed_versions=counts(returned), review_field_geometry={'title': title_box, 'topic': topic_box})

            verify_blocked(2, '03-two-unresolved-submit-blocked')
            go(student, work_path + 'edit/')
            ready(student)
            resolve_first(student)
            wait_saved(student)
            assert sum(not note['resolved'] for note in state(student)['comments']) == 1
            verify_blocked(1, '04-one-unresolved-submit-blocked')
            go(student, work_path + 'edit/')
            ready(student)
            resolve_all(student)
            go(student, work_path + 'submit/')
            expect(student.get_by_role('button', name='Подтвердить отправку', exact=True)).to_be_enabled()
            record('Two unresolved comments and one unresolved comment each block the UI and a valid-CSRF direct POST without new versions or events; resolving all autosaves and enables submission')

            go(student, work_path)
            review_version = student.locator('main details.history-item').filter(has=student.locator('summary').filter(has_text=re.compile(r'^Версия 2\b')))
            review_version.locator('summary').click()
            review_version.get_by_role('link', name='Восстановить проверенную копию', exact=True).click()
            student.locator('#id_confirm').check()
            click_submit(student, 'Восстановить текст и замечания')
            ready(student)
            expect(student.locator('[data-comment-card]')).to_have_count(2)
            assert all(not note['resolved'] for note in state(student)['comments'])
            expect(student.locator('#id_title')).to_have_value(REVIEW_TITLE)
            assert student.locator('#id_topic').input_value() == topic_ids[TOPICS[1]]
            verify_blocked(2, '05-restored-review-blocked-again')
            go(student, work_path + 'edit/')
            ready(student)
            resolve_all(student)
            go(student, work_path + 'submit/')
            expect(student.get_by_role('button', name='Подтвердить отправку', exact=True)).to_be_enabled()
            student.locator('#id_confirm').check()
            click_submit(student, 'Подтвердить отправку')
            resubmitted = history()
            assert [version['number'] for version in resubmitted['versions']] == [1, 2, 3]
            assert resubmitted['versions'][0] == initial['versions'][0]
            assert resubmitted['versions'][2]['body_html'] == original_html
            record('Restoring reviewed version 2 restores unresolved comments and blocks submission again; resolving and autosaving permits exactly one new submitted version 3', resubmitted_versions=counts(resubmitted))

            go(moderator, work_path + 'decision/')
            ready(moderator)
            expect(moderator.locator('#id_review_title')).to_have_value(REVIEW_TITLE)
            moderator.locator('#id_review_title').fill(PUBLIC_TITLE)
            moderator.locator('#id_review_topic').select_option(topic_ids[TOPICS[2]])
            moderator.locator('#id_action').select_option('APPROVED')
            moderator.locator('#id_confirm').check()
            click_submit(moderator, 'Сохранить подтверждённое решение')
            final = history()
            assert [version['number'] for version in final['versions']] == [1, 2, 3, 4]
            assert final['versions'][0] == initial['versions'][0]
            assert PUBLIC_TITLE in final['versions'][3]['summary']
            assert TOPICS[2] in final['versions'][3]['metadata']
            assert all(version['body_html'] == original_html for version in final['versions'])
            for version in final['versions']:
                response = student.request.get(BASE + version['download'])
                assert response.status == 200 and sha256(response.body()) == sha256(source_file.body())
            go(guest, '/research/public/' + work_id + '/')
            expect(guest.get_by_role('heading', name=PUBLIC_TITLE, exact=True)).to_be_visible()
            # Compare stored text; the eyebrow's visual uppercase transform
            # changes inner_text() without changing the selected topic.
            assert TOPICS[2] in guest.locator('.metadata .eyebrow').first.text_content()
            public_body = guest.locator('[data-document-readonly-content]').first
            assert public_body.inner_html() == original_html
            assert public_body.locator('ul li').count() == 2
            assert guest.locator('[data-readonly-comment-card],[data-comment-card],[data-comment-id]').count() == 0
            assert all(note not in guest.content() for note in NOTES)
            image_response = guest.request.get(BASE + public_body.locator('img').first.get_attribute('src'))
            assert image_response.status == 200 and sha256(image_response.body()) == image_hash
            pdf_response = guest.request.get(BASE + '/research/public/' + work_id + '/download/')
            assert pdf_response.status == 200 and pdf_response.body() == attachment.read_bytes()
            assert pdf_response.headers.get('content-type') == 'application/pdf'
            assert 'attachment' in pdf_response.headers.get('content-disposition', '')
            assert pdf_response.headers.get('x-content-type-options') == 'nosniff'
            paper_width(guest, '[data-document-readonly-content]', 'public_reader')
            shot(guest, '06-public-metadata-corrected')
            stress_layout(guest,'public-long-metadata')
            guest.set_viewport_size({'width': 390, 'height': 844})
            assert guest.evaluate('document.documentElement.scrollWidth <= innerWidth')
            shot(guest, '07-public-mobile')
            record('Approval with another metadata correction publishes version 4: guest sees the new title/topic, unchanged document HTML, image and PDF bytes, and no private annotations', final_versions=counts(final), public_title=PUBLIC_TITLE, public_topic=TOPICS[2], public_body_sha256=sha256(public_body.inner_html().encode()), public_image_sha256=sha256(image_response.body()), public_file_sha256=sha256(pdf_response.body()))
            assert report['javascript_errors'] == [], report['javascript_errors']
            report['status'] = 'passed'
            write_report()
            print('RESULT', REPORT, flush=True)
        except Exception as error:
            report['status'] = 'failed'
            report['failure'] = type(error).__name__ + ': ' + str(error)
            for role, page in pages.items():
                try:
                    shot(page, 'failure-' + role)
                except Exception:
                    pass
            write_report()
            raise
        finally:
            browser.close()


if __name__ == '__main__':
    run()
