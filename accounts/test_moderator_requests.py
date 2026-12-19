from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from archive.models import Division, Section
from research.models import Notification, Work, WorkDraft, WorkVersion
from research.services import save_draft, submit_work
from research import test_document as fixtures

from .models import AssignmentEvent, Membership, User


REQUEST = {'title': 'Название из заявки', 'abstract': 'Аннотация из заявки'}


class ModeratorRequestTests(TestCase):
    setUp = fixtures.DocumentWorkflowTests.setUp

    def request_url(self, division=None):
        return reverse('accounts:moderator_request', args=[(division or self.division).pk])

    def make_work(self):
        return save_draft(self.student, None, {
            'section': self.section, 'title': 'Название черновика',
            'abstract': 'Аннотация черновика', 'keywords': 'история', 'body': fixtures.text_document(),
        })

    def unassigned(self):
        overview = self.curator_client.get(reverse('research:index')).context['overview']
        users = self.curator_client.get(reverse('accounts:users'), {'view': 'unassigned'})
        self.assertEqual(overview['unassigned'], users.context['unassigned_count'])
        self.assertEqual(overview['unassigned'], users.context['page_obj'].paginator.count)
        return overview['unassigned']

    def test_request_is_independent_of_drafts_and_required_for_first_assignment(self):
        membership = Membership.objects.get(user=self.student, division=self.division)
        Membership.objects.filter(pk=membership.pk).update(assigned_moderator=None)
        assignment = reverse('accounts:assignment', args=[self.student.pk])
        post = {'division_id': self.division.pk, 'moderator': self.moderator.pk}
        self.assertEqual(self.unassigned(), 0)
        self.assertContains(self.client.get(reverse('research:index')), 'Подать заявку на модератора')
        self.assertEqual(self.client.post(self.request_url(), {**REQUEST, 'abstract': '   '}).status_code, 200)
        self.curator_client.post(assignment, post)
        self.assertEqual(self.unassigned(), 0)
        membership.refresh_from_db()
        self.assertIsNone(membership.assigned_moderator_id)

        self.assertEqual(self.client.post(self.request_url(), REQUEST).status_code, 302)
        self.assertEqual(self.unassigned(), 1)
        self.assertFalse(Work.objects.filter(owner=self.student).exists())
        detail = reverse('accounts:user_detail', args=[self.student.pk])
        for value in REQUEST.values():
            self.assertContains(self.curator_client.get(detail), value)
        self.assertEqual(self.mod_client.get(detail).status_code, 403)
        self.assertEqual(self.curator_client.post(assignment, post).status_code, 302)
        membership.refresh_from_db()
        self.assertEqual(membership.assigned_moderator_id, self.moderator.pk)
        self.assertEqual(self.unassigned(), 0)
        self.client.post(self.request_url(), {**REQUEST, 'title': 'Подмена заявки'})
        membership.refresh_from_db()
        self.assertEqual(membership.moderator_request_title, REQUEST['title'])

    def test_assignment_shows_work_metadata_and_filters_unavailable_categories(self):
        membership = Membership.objects.get(user=self.student, division=self.division)
        Membership.objects.filter(pk=membership.pk).update(assigned_moderator=None)
        work = self.make_work().draft
        self.assertEqual(self.unassigned(), 0)
        self.client.post(self.request_url(), REQUEST)
        detail = reverse('accounts:user_detail', args=[self.student.pk])
        page = self.curator_client.get(detail)
        self.assertContains(page, f'{self.section.name} — {work.title}')
        self.assertContains(page, work.abstract)
        self.section.is_active = False
        self.section.save(update_fields=['is_active'])
        self.assertNotContains(self.curator_client.get(detail), work.abstract)
        self.assertEqual(self.mod_client.post(self.request_url(), REQUEST).status_code, 403)
        foreign = Division.objects.create(name='Чужой раздел', description='Описание чужого раздела')
        self.assertEqual(self.client.post(self.request_url(foreign), REQUEST).status_code, 404)

    def test_confirmed_reset_is_section_scoped_and_reopens_pending_works(self):
        membership = Membership.objects.get(user=self.student, division=self.division)
        Membership.objects.filter(pk=membership.pk).update(
            moderator_request_title=REQUEST['title'], moderator_request_abstract=REQUEST['abstract'],
        )
        self.section.division.uses_topics = False
        self.section.division.save(update_fields=['uses_topics'])
        work = self.make_work()
        work = submit_work(self.student, work.pk, work.draft_revision, True)
        prior_version = work.current_version
        prior_revision = work.draft_revision
        # A retained submission can exist without a draft in older data.
        WorkDraft.objects.filter(work=work).delete()
        published = self.make_work()
        published_version = WorkVersion.objects.create(work=published, number=1, title='Публикация', section=self.section)
        Work.objects.filter(pk=published.pk).update(
            status=Work.Status.PUBLISHED, current_version=published_version,
            published_version=published_version, published_at=timezone.now(),
        )

        waiting = Membership.objects.get(user=self.other, division=self.division)
        Membership.objects.filter(pk=waiting.pk).update(
            moderator_request_title=REQUEST['title'], moderator_request_abstract=REQUEST['abstract'],
        )
        second = Division.objects.create(name='Другой раздел', description='Другая площадка')
        second_category = Section.objects.create(division=second, name='Работы', description='Описание')
        second_membership = Membership.objects.create(user=self.student, division=second, assigned_moderator=self.moderator)
        Membership.objects.create(user=self.moderator, division=second, moderator_status=User.ModeratorStatus.APPROVED)
        other_work = Work.objects.create(owner=self.student, division=second, status=Work.Status.PENDING_REVIEW)
        snapshot = WorkVersion.objects.create(work=other_work, number=1, section=second_category)
        Work.objects.filter(pk=other_work.pk).update(current_version=snapshot)
        reset_url = reverse('accounts:moderator_reset')
        self.assertEqual(self.unassigned(), 1)
        self.assertContains(self.curator_client.get(reset_url), 'Подтверждаю сброс назначений')
        self.assertEqual(self.curator_client.post(reset_url, {'division': self.division.pk}).status_code, 200)
        data = {'division': self.division.pk, 'confirm': 'on'}
        self.assertEqual(self.client.post(reset_url, data).status_code, 403)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.curator)
        self.assertEqual(csrf_client.post(reset_url, data).status_code, 403)
        self.assertEqual(self.curator_client.post(reset_url, data).status_code, 302)
        for updated in [membership, waiting]:
            updated.refresh_from_db()
            self.assertIsNone(updated.assigned_moderator_id)
            self.assertEqual(updated.moderator_request_title, '')
            self.assertEqual(updated.moderator_request_abstract, '')
        self.assertEqual(self.unassigned(), 0)
        second_membership.refresh_from_db()
        self.assertEqual(second_membership.assigned_moderator_id, self.moderator.pk)
        other_work.refresh_from_db()
        self.assertEqual(other_work.status, Work.Status.PENDING_REVIEW)
        published.refresh_from_db()
        self.assertEqual(published.status, Work.Status.PUBLISHED)
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.DRAFT)
        self.assertEqual(work.current_version_id, prior_version.pk)
        self.assertEqual(work.draft_revision, prior_revision + 1)
        self.assertEqual(work.draft.abstract, prior_version.abstract)
        self.assertTrue(Notification.objects.filter(user=self.student, work=work, event__action='MODERATOR_RESET_DRAFT').exists())
        self.assertEqual(AssignmentEvent.objects.get(student=self.student, division=self.division).previous_moderator_id, self.moderator.pk)
        self.assertEqual(self.mod_client.get(reverse('research:decision', args=[work.pk])).status_code, 404)
        self.curator_client.post(reset_url, data)
        self.assertEqual(work.events.filter(action='MODERATOR_RESET_DRAFT').count(), 1)
        self.assertEqual(self.client.post(self.request_url(), REQUEST).status_code, 302)
        self.assertEqual(self.unassigned(), 1)
        self.curator_client.post(reverse('accounts:assignment', args=[self.student.pk]), {
            'division_id': self.division.pk, 'moderator': self.moderator.pk,
        })
        work = submit_work(self.student, work.pk, work.draft_revision, True)
        self.assertEqual(work.current_version.number, 2)
        self.assertEqual(self.mod_client.get(reverse('research:decision', args=[work.pk])).status_code, 200)
