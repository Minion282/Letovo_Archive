"""Independent abuse cases for likes, readers and review proposals in V1.7."""
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, close_old_connections, transaction
from django.http import Http404
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from accounts.models import User, Membership
from archive.models import Topic
from . import test_document as support
from .document import clean_annotations, clean_document, render_document, strip_comments, validate_review
from .likes import set_work_like, with_likes
from .likes_models import WorkLike
from .models import Work, WorkDraft, WorkVersion, ModerationDecision
from .services import decide_work, prepare_document, restore_reviewed_document, save_draft, submit_work
from .suggestions import clean_annotation, document_positions, validate_suggestions


def make_draft(case, actor=None):
    return save_draft(actor or case.student, None, {
        'division': case.division, 'title': 'Проверяемая работа',
        'abstract': 'Описание исследования', 'kind': 'RESEARCH',
        'research_year': 2004, 'section': case.section,
        'keywords': 'история', 'body': support.text_document('Исходный текст'),
        'annotations': [],
    })


def make_published(case):
    work = make_draft(case)
    submit_work(case.student, work.pk, work.draft_revision, True)
    work.refresh_from_db()
    decide_work(case.moderator, work.pk, work.current_version_id, 'APPROVED', confirm=True)
    work.refresh_from_db()
    return work


def proposal(*, start=1, end=1, text='Дополнение', resolved=False):
    return {
        'id': str(uuid4()), 'text': 'Предлагаемая правка', 'resolved': resolved,
        'kind': 'suggestion',
        'suggestion': {'from': start, 'to': end, 'text': text},
        'position': {'from': start, 'to': end},
    }


class LikeRequestSecurityTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def post_like(self, work, payload, client=None):
        return (client or self.client).post(reverse('research:work_like', args=[work.pk]),
                                          data=json.dumps(payload), content_type='application/json')

    def test_only_authenticated_csrf_protected_posts_can_cast_a_like(self):
        work = make_published(self)
        url = reverse('research:work_like', args=[work.pk])
        self.assertEqual(Client().post(url, data='{"liked":true}', content_type='application/json').status_code, 401)
        self.assertEqual(self.client.get(url).status_code, 405)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.student)
        self.assertEqual(self.post_like(work, {'liked': True}, csrf).status_code, 403)
        self.assertFalse(WorkLike.objects.exists())
        csrf.get(reverse('accounts:profile'))
        response = csrf.post(url, data='{"liked":true}', content_type='application/json',
                             HTTP_X_CSRFTOKEN=csrf.cookies['csrftoken'].value)
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(WorkLike.objects.get().user_id, self.student.pk)

    def test_client_identity_and_count_are_never_trusted(self):
        work = make_published(self)
        payloads = [
            {'liked': True, 'user': self.other.pk},
            {'liked': True, 'count': 999999},
            {'liked': True, 'role': 'CURATOR'},
            {'liked': 1}, {'liked': 'true'}, {'liked': None}, [], {},
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                self.assertEqual(self.post_like(work, payload).status_code, 400)
        url = reverse('research:work_like', args=[work.pk])
        self.assertEqual(self.client.post(url, {'liked': 'true'}).status_code, 400)
        self.assertEqual(self.client.post(url, data='{"liked":true,', content_type='application/json').status_code, 400)
        self.assertEqual(self.client.post(url, data=' ' * 257, content_type='application/json').status_code, 400)
        self.assertFalse(WorkLike.objects.exists())

    def test_desired_state_is_idempotent_and_counts_remain_per_account(self):
        work = make_published(self)
        for _ in range(3):
            self.assertEqual(self.post_like(work, {'liked': True}).json(), {'liked': True, 'count': 1})
        self.assertEqual(self.post_like(work, {'liked': True}, self.other_client).json()['count'], 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            WorkLike.objects.create(work=work, user=self.student)
        for _ in range(3):
            self.assertEqual(self.post_like(work, {'liked': False}).json(), {'liked': False, 'count': 1})
        self.assertEqual(list(WorkLike.objects.values_list('user_id', flat=True)), [self.other.pk])
        self.assertEqual(with_likes(Work.objects.all()).get(pk=work.pk).like_count, 1)

    def test_only_exact_current_public_scope_accepts_likes(self):
        work = make_published(self)
        private = make_draft(self)
        self.assertEqual(self.post_like(private, {'liked': True}).status_code, 404)
        for field, value in [('status', Work.Status.WITHDRAWN), ('status', Work.Status.PENDING_REVIEW)]:
            original = getattr(work, field)
            Work.objects.filter(pk=work.pk).update(**{field: value})
            self.assertEqual(self.post_like(work, {'liked': True}).status_code, 404)
            Work.objects.filter(pk=work.pk).update(**{field: original})
        with self.assertRaises(IntegrityError), transaction.atomic():
            Work.objects.filter(pk=work.pk).update(published_version=None)
        for obj in (self.division, self.section):
            type(obj).objects.filter(pk=obj.pk).update(is_deleted=True)
            self.assertEqual(self.post_like(work, {'liked': True}).status_code, 404)
            type(obj).objects.filter(pk=obj.pk).update(is_deleted=False)
        self.division.uses_topics = True
        self.division.save(update_fields=['uses_topics'])
        topic = Topic.objects.create(section=self.section, name='Закрытая тема', description='Описание темы')
        # A new immutable version gives the published work a topic to close.
        work = save_draft(self.curator, work.pk, {'topic': topic}, work.draft_revision, commit_curator=True)
        Topic.objects.filter(pk=topic.pk).update(is_deleted=True)
        self.assertEqual(self.post_like(work, {'liked': True}).status_code, 404)
        self.assertFalse(WorkLike.objects.exists())

    def test_inactive_database_account_cannot_use_a_stale_service_actor(self):
        work = make_published(self)
        stale = User.objects.get(pk=self.student.pk)
        User.objects.filter(pk=stale.pk).update(is_active=False)
        stale.is_active = True
        stale.role = User.Role.CURATOR
        with self.assertRaises(PermissionDenied):
            set_work_like(stale, work.pk, True)
        self.assertFalse(WorkLike.objects.exists())


class LikeConcurrencySecurityTests(TransactionTestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def test_parallel_duplicate_like_and_unlike_requests_preserve_one_row(self):
        work = make_published(self)
        actor_id, work_id = self.student.pk, work.pk

        def concurrent_state(liked):
            barrier = Barrier(4)

            def request(_):
                close_old_connections()
                try:
                    actor = User.objects.get(pk=actor_id)
                    barrier.wait(timeout=15)
                    return set_work_like(actor, work_id, liked)
                finally:
                    close_old_connections()

            with ThreadPoolExecutor(max_workers=4) as executor:
                return list(executor.map(request, range(4)))

        self.assertEqual(concurrent_state(True), [{'liked': True, 'count': 1}] * 4)
        self.assertEqual(WorkLike.objects.filter(work=work, user=self.student).count(), 1)
        self.assertEqual(concurrent_state(False), [{'liked': False, 'count': 0}] * 4)
        self.assertFalse(WorkLike.objects.exists())


class ReaderPrivilegeSecurityTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def test_public_registration_cannot_choose_privileges_or_an_external_return_url(self):
        visitor = Client()
        url = reverse('accounts:register', args=['reader'])
        payload = {
            'full_name': 'Новый читатель', 'email': 'new-reader@security.test',
            'password1': 'ReaderUniquePass7!', 'password2': 'ReaderUniquePass7!',
            'role': 'CURATOR', 'is_staff': 'on', 'is_superuser': 'on',
            'assigned_moderator': self.moderator.pk, 'moderator_status': 'APPROVED',
            'next': '//attacker.example.test/steal',
        }
        csrf = Client(enforce_csrf_checks=True)
        self.assertEqual(csrf.post(url, payload).status_code, 403)
        self.assertFalse(User.objects.filter(email=payload['email']).exists())
        response = visitor.post(url, payload)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('archive:home'))
        reader = User.objects.get(email=payload['email'])
        self.assertEqual(reader.role, 'READER')
        self.assertFalse(reader.is_staff)
        self.assertFalse(reader.is_superuser)
        self.assertIsNone(reader.assigned_moderator_id)
        self.assertEqual(reader.moderator_status, 'PENDING')
        self.assertFalse(Membership.objects.filter(user=reader).exists())

    @override_settings(AUTH_THROTTLE_ENABLED=True, AUTH_THROTTLE_IP_LIMIT=1,
                       AUTH_THROTTLE_IDENTITY_LIMIT=1)
    def test_reader_registration_and_code_enrollment_share_the_ip_attempt_limit(self):
        visitor = Client()
        self.assertEqual(visitor.post(reverse('accounts:register', args=['reader']),
                                     {'email': 'not-an-email'}, REMOTE_ADDR='192.0.2.117').status_code, 200)
        reader = User.objects.create_user('limited-reader@security.test', 'ReaderPass7!',
                                          full_name='Читатель', role='READER')
        visitor.force_login(reader)
        response = visitor.post(reverse('accounts:connect', args=['moderator']),
                                {'archive_code': 'guessed-code'}, REMOTE_ADDR='192.0.2.117')
        self.assertEqual(response.status_code, 429)
        self.assertIn('no-store', response['Cache-Control'])
        reader.refresh_from_db()
        self.assertEqual(reader.role, 'READER')
        self.assertFalse(Membership.objects.filter(user=reader).exists())

    def test_reader_can_like_but_cannot_gain_research_or_management_permissions(self):
        reader = User.objects.create_user('reader@security.test', 'ReaderPass7!',
                                          full_name='Читатель', role='READER')
        client = Client()
        client.force_login(reader)
        public = make_published(self)
        private = make_draft(self)
        self.assertEqual(client.get(reverse('research:public_detail', args=[public.pk])).status_code, 200)
        self.assertEqual(client.post(reverse('research:work_like', args=[public.pk]),
                                    data='{"liked":true}', content_type='application/json').status_code, 200)
        for route, args in [
            ('research:detail', [private.pk]), ('research:edit', [private.pk]),
            ('research:decision', [public.pk]), ('research:visibility', [public.pk]),
            ('accounts:users', []), ('accounts:user_detail', [self.student.pk]),
            ('archive:organization_settings', []), ('archive:division_code', [self.division.pk]),
            ('research:new', []),
        ]:
            with self.subTest(route=route):
                self.assertIn(client.get(reverse(route, args=args)).status_code, (403, 404))
        reader.role = 'CURATOR'
        with self.assertRaises(PermissionDenied):
            save_draft(reader, None, {'division': self.division})
        with self.assertRaises(PermissionDenied):
            prepare_document(reader, str(uuid4()), self.division)
        with self.assertRaises(Http404):
            save_draft(reader, private.pk, {'title': 'Подмена'}, private.draft_revision)
        with self.assertRaises(Http404):
            decide_work(reader, public.pk, public.current_version_id, 'APPROVED', confirm=True)
        private.draft.refresh_from_db()
        self.assertEqual(private.draft.title, 'Проверяемая работа')
        self.assertFalse(Membership.objects.filter(user_id=reader.pk).exists())


class ProposalSchemaSecurityTests(SimpleTestCase):
    def test_unknown_fields_bad_ranges_and_invalid_unicode_are_rejected(self):
        good = proposal()
        cases = []
        for key, value in [('role', 'CURATOR'), ('resolved', 'yes'), ('kind', 'html')]:
            cases.append(dict(good, **{key: value}))
        for value in [-1, True, 1.0, '1', 1000001]:
            bad = copy.deepcopy(good)
            bad['suggestion']['from'] = value
            cases.append(bad)
        for text in ['x' * 3001, '\x00', '\ud800']:
            bad = copy.deepcopy(good)
            bad['suggestion']['text'] = text
            cases.append(bad)
        bad = copy.deepcopy(good)
        bad['suggestion']['html'] = '<img onerror=alert(1)>'
        cases.append(bad)
        bad = copy.deepcopy(good)
        bad.pop('kind')
        cases.append(bad)
        cases.append(proposal(text=''))
        for value in cases:
            with self.subTest(value=repr(value)), self.assertRaises(ValidationError):
                clean_annotation(value)

    def test_source_positions_reject_surrogate_splits_moved_and_outside_anchors(self):
        body = clean_document(support.text_document('А😀Б'))
        size, boundaries = document_positions(body)
        self.assertEqual(size, 6)
        self.assertNotIn(3, boundaries)
        for note in [proposal(start=3), proposal(start=7), proposal(resolved=True)]:
            with self.subTest(note=note), self.assertRaises(ValidationError):
                validate_suggestions([clean_annotation(note)], body)
        moved = proposal()
        moved['position'] = {'from': 2, 'to': 2}
        with self.assertRaises(ValidationError):
            validate_suggestions([clean_annotation(moved)], body)
        self.assertEqual(len(validate_suggestions([clean_annotation(proposal(start=2, end=4))], body)), 1)

    def test_suggestion_is_data_and_cannot_mutate_the_reviewed_body(self):
        body = support.text_document('Оригинал')
        note = proposal(text='<img src=x onerror=alert(1)>')
        cleaned_body, comments = validate_review(body, [note], body)
        self.assertEqual(strip_comments(cleaned_body), clean_document(body))
        self.assertEqual(comments[0]['suggestion']['text'], note['suggestion']['text'])
        forged = support.text_document('Подменённый текст')
        with self.assertRaises(ValidationError):
            validate_review(forged, [note], body)


class ProposalWorkflowSecurityTests(TestCase):
    setUp = support.DocumentWorkflowTests.setUp

    def reviewed(self):
        work = make_draft(self)
        submit_work(self.student, work.pk, work.draft_revision, True)
        work.refresh_from_db()
        source = work.current_version
        note = proposal(start=1, end=9, text='Уточнённый')
        decide_work(self.moderator, work.pk, source.pk, 'CHANGES_REQUESTED',
                    comment='Уточните формулировку.', confirm=True,
                    annotated_body=source.body, annotations=[note])
        work.refresh_from_db()
        return work, source, note

    def test_author_cannot_remove_rewrite_or_replace_a_moderator_proposal(self):
        work, source, note = self.reviewed()
        revision = work.draft_revision
        forged = []
        replacement = copy.deepcopy(note)
        replacement['suggestion']['text'] = 'Подмена предложения'
        forged.append([replacement])
        replacement = copy.deepcopy(note)
        replacement['suggestion']['from'] = 2
        forged.append([replacement])
        replacement = copy.deepcopy(note)
        replacement['id'] = str(uuid4())
        forged.append([replacement])
        forged.append([{'id': note['id'], 'text': note['text'], 'resolved': False}])
        forged.append([])
        for comments in forged:
            with self.subTest(comments=comments), self.assertRaises(ValidationError):
                save_draft(self.student, work.pk, {'annotations': comments}, revision)
        with self.assertRaises(ValidationError):
            submit_work(self.student, work.pk, revision, True)
        work.refresh_from_db()
        self.assertEqual(work.draft_revision, revision)
        self.assertEqual(work.status, Work.Status.CHANGES_REQUESTED)
        self.assertEqual(work.versions.count(), 1)
        self.assertEqual(work.draft.annotations, [note])
        source.refresh_from_db()
        self.assertEqual(source.body, support.text_document('Исходный текст'))

    def test_acceptance_and_restore_keep_immutable_review_and_cross_owner_scope(self):
        work, source, note = self.reviewed()
        decision = ModerationDecision.objects.get(version=source)
        source_body = copy.deepcopy(source.body)
        with self.assertRaises(Http404):
            save_draft(self.other, work.pk, {'annotations': [dict(note, resolved=True)]}, work.draft_revision)
        accepted = dict(note, resolved=True)
        work = save_draft(self.student, work.pk, {
            'body': support.text_document('Уточнённый текст'), 'annotations': [accepted],
        }, work.draft_revision)
        # Undo may reopen the same suggestion after autosave, without changing
        # its immutable reviewed source or granting access to another owner.
        work = save_draft(self.student, work.pk, {
            'body': source_body, 'annotations': [note],
        }, work.draft_revision)
        self.assertFalse(work.draft.annotations[0]['resolved'])
        with self.assertRaises(ValidationError):
            submit_work(self.student, work.pk, work.draft_revision, True)
        decision.refresh_from_db()
        source.refresh_from_db()
        self.assertEqual(decision.annotations, [note])
        self.assertEqual(source.body, source_body)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ModerationDecision.objects.filter(pk=decision.pk).update(annotations=[])
        with self.assertRaises(DatabaseError), transaction.atomic():
            WorkVersion.objects.filter(pk=source.pk).update(body={})
        restore_reviewed_document(self.student, work.pk, source.pk, work.draft_revision, True)
        work.refresh_from_db()
        self.assertEqual(work.draft.body, decision.annotated_body)
        self.assertEqual(work.draft.annotations, [note])
        with self.assertRaises(ValidationError):
            submit_work(self.student, work.pk, work.draft_revision, True)
        work = save_draft(self.student, work.pk, {
            'body': support.text_document('Уточнённый текст'), 'annotations': [accepted],
        }, work.draft_revision)
        submit_work(self.student, work.pk, work.draft_revision, True)
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.PENDING_REVIEW)
        self.assertEqual(work.versions.count(), 2)
        self.assertEqual(work.current_version.body, support.text_document('Уточнённый текст'))

    def test_moderator_cannot_smuggle_direct_body_edits_or_outside_proposals(self):
        work = make_draft(self)
        submit_work(self.student, work.pk, work.draft_revision, True)
        work.refresh_from_db()
        source = work.current_version
        for body, note in [
            (support.text_document('Подменённое исследование'), proposal()),
            (source.body, proposal(start=99999, end=99999)),
            (source.body, proposal(resolved=True)),
        ]:
            with self.subTest(body=body, note=note), self.assertRaises(ValidationError):
                decide_work(self.moderator, work.pk, source.pk, 'CHANGES_REQUESTED',
                            comment='Причина', confirm=True, annotated_body=body, annotations=[note])
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.PENDING_REVIEW)
        self.assertFalse(ModerationDecision.objects.filter(version=source).exists())
        source.refresh_from_db()
        self.assertEqual(source.body, support.text_document('Исходный текст'))


class ClosedTableSchemaSecurityTests(SimpleTestCase):
    def table(self, attrs=None, cell_attrs=None):
        return {'type': 'doc', 'content': [{'type': 'table', 'attrs': attrs or {}, 'content': [
            {'type': 'tableRow', 'content': [{'type': 'tableCell', 'attrs': cell_attrs or {},
                'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': '<script>alert(1)</script>'}]}]}]}
        ]}]}

    def test_unknown_html_css_and_oversized_column_attrs_are_rejected(self):
        for attrs in [{'style': 'width:expression(alert(1))'}, {'onclick': 'bad()'},
                      {'width': '100%;background:url(https://example.test)'}, {'width': True},
                      {'width': 1000000}, {'align': 'left;float:right'}, {'align': ['left']}]:
            with self.subTest(attrs=attrs), self.assertRaises(ValidationError):
                clean_document(self.table(attrs))
        for attrs in [{'colwidth': [1200000]}, {'colwidth': [True]}, {'colspan': 99999},
                      {'rowspan': -1}, {'colspan': 2, 'colwidth': [100]}, {'style': 'color:red'}]:
            with self.subTest(cell_attrs=attrs), self.assertRaises(ValidationError):
                clean_document(self.table(cell_attrs=attrs))
        html = str(render_document(clean_document(self.table())))
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<script>', html)

    def test_numbering_type_is_closed_and_text_input_never_becomes_html(self):
        for kind in ('1', 'a', 'A', 'i', 'I'):
            body = {'type': 'doc', 'content': [{'type': 'orderedList', 'attrs': {'type': kind}, 'content': [
                {'type': 'listItem', 'content': [{'type': 'paragraph', 'content': [
                    {'type': 'text', 'text': '<img src=x onerror=alert(1)>'}]}]}
            ]}]}
            html = str(render_document(clean_document(body)))
            self.assertIn('&lt;img ', html)
            self.assertNotIn('<img ', html)
        for kind in ('lower-roman', 'I" onclick="alert(1)', True, ['a']):
            bad = copy.deepcopy(body)
            bad['content'][0]['attrs']['type'] = kind
            with self.subTest(kind=kind), self.assertRaises(ValidationError):
                clean_document(bad)

    def test_table_dimensions_and_merged_geometry_are_bounded(self):
        cell = self.table()['content'][0]['content'][0]['content'][0]
        row = {'type': 'tableRow', 'content': [copy.deepcopy(cell)]}
        for table in [
            {'type': 'table', 'content': [copy.deepcopy(row) for _ in range(21)]},
            {'type': 'table', 'content': [{'type': 'tableRow', 'content': [copy.deepcopy(cell) for _ in range(21)]}]},
            {'type': 'table', 'content': [copy.deepcopy(row), {'type': 'tableRow', 'content': [copy.deepcopy(cell), copy.deepcopy(cell)]}]},
        ]:
            with self.subTest(rows=len(table['content'])), self.assertRaises(ValidationError):
                clean_document({'type': 'doc', 'content': [table]})

    def test_invalid_unicode_is_a_validation_error(self):
        bad = support.text_document('\ud800')
        for value in (bad, json.dumps(bad), '\ud800'):
            with self.subTest(value=repr(value)), self.assertRaises(ValidationError):
                clean_document(value)
