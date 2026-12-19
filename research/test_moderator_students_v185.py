from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from accounts.models import Membership, User
from archive.models import ArchiveSettings, Division, Section, Topic
from research.models import Work, WorkDraft, WorkVersion
from research.test_document import text_document


class AssignedStudentsDirectoryTests(TestCase):
    def setUp(self):
        ArchiveSettings.objects.create(name='Архив', description='Описание')
        self.division=Division.objects.create(name='Первый раздел',description='Описание')
        self.second=Division.objects.create(name='Второй раздел',description='Описание')
        self.mod=User.objects.create_user('mod-directory@example.test','Password-123!',role='MODERATOR',full_name='Модератор')
        self.other_mod=User.objects.create_user('other-directory@example.test','Password-123!',role='MODERATOR',full_name='Другой модератор')
        self.mod_member=Membership.objects.create(user=self.mod,division=self.division,moderator_status='APPROVED')
        self.empty_student=User.objects.create_user('new-directory@example.test','Password-123!',role='STUDENT',full_name='Ученик без работ',school_class='10А')
        self.foreign_student=User.objects.create_user('foreign-directory@example.test','Password-123!',role='STUDENT',full_name='Чужой ученик')
        Membership.objects.create(user=self.empty_student,division=self.division,assigned_moderator=self.mod)
        Membership.objects.create(user=self.foreign_student,division=self.division,assigned_moderator=self.other_mod)
        self.url=reverse('research:moderator_students')
        self.client.force_login(self.mod)
        self.select(self.division)
    def select(self,division):
        session=self.client.session;session['active_division_id']=division.pk;session.save()
    def test_all_assigned_students_include_no_works_and_do_not_expose_other_assignments(self):
        self.assertFalse(Work.objects.filter(owner=self.empty_student).exists())
        response=self.client.get(self.url)
        self.assertContains(response,'Ученик без работ');self.assertContains(response,'10А')
        self.assertNotContains(response,'Чужой ученик')
        self.assertEqual(response.context['page_obj'].paginator.count,1)
        self.assertIn('no-store',response['Cache-Control'])
    def test_same_moderator_other_division_is_scoped_and_requires_approval_there(self):
        member=Membership.objects.create(user=self.mod,division=self.second,moderator_status='PENDING')
        Membership.objects.create(user=self.foreign_student,division=self.second,assigned_moderator=self.mod)
        self.select(self.second);self.assertEqual(self.client.get(self.url).status_code,403)
        member.moderator_status='APPROVED';member.save(update_fields=['moderator_status'])
        response=self.client.get(self.url);self.assertContains(response,'Чужой ученик');self.assertNotContains(response,'Ученик без работ')
        self.select(self.division);response=self.client.get(self.url);self.assertNotContains(response,'Чужой ученик')
    def test_only_current_approved_active_moderator_has_access(self):
        self.mod_member.moderator_status='PENDING';self.mod_member.save(update_fields=['moderator_status']);self.assertEqual(self.client.get(self.url).status_code,403)
        self.mod_member.moderator_status='APPROVED';self.mod_member.save(update_fields=['moderator_status'])
        self.mod.is_active=False;self.mod.save(update_fields=['is_active']);self.assertEqual(self.client.get(self.url).status_code,302)
        self.client.force_login(self.empty_student);self.assertEqual(self.client.get(self.url).status_code,403)
        reader=User.objects.create_user('reader-directory@example.test','Password-123!',role='READER',full_name='Читатель');self.client.force_login(reader);self.assertEqual(self.client.get(self.url).status_code,403)
    def test_no_selected_scope_asks_to_choose_and_archived_division_not_exposed(self):
        Membership.objects.create(user=self.mod,division=self.second,moderator_status='APPROVED')
        session=self.client.session;session.pop('active_division_id',None);session.save()
        self.assertRedirects(self.client.get(self.url),reverse('accounts:choose_division'),fetch_redirect_response=False)
        self.second.is_active=False;self.second.save(update_fields=['is_active'])
        self.select(self.second);response=self.client.get(self.url)
        self.assertContains(response,'Ученик без работ');self.assertNotContains(response,'Чужой ученик')
    def test_disabled_pupil_still_in_full_roster(self):
        self.empty_student.is_active=False;self.empty_student.save(update_fields=['is_active'])
        self.assertContains(self.client.get(self.url),'Аккаунт отключён')
    def test_roster_pagination_keeps_every_assignment_accessible(self):
        users=User.objects.bulk_create([User(email=f'roster-{i}@example.test',full_name=f'Ученик {i:03}',role='STUDENT') for i in range(40)])
        Membership.objects.bulk_create([Membership(user=user,division=self.division,assigned_moderator=self.mod) for user in users])
        first=self.client.get(self.url);second=self.client.get(self.url+'?page=2')
        self.assertEqual(first.context['page_obj'].paginator.count,41)
        self.assertEqual(len(first.context['page_obj']),40);self.assertEqual(len(second.context['page_obj']),1)
        self.assertContains(first,'Следующая');self.assertContains(second,'Предыдущая')

    def test_table_uses_request_until_student_selects_work(self):
        Membership.objects.filter(user=self.empty_student, division=self.division).update(
            moderator_request_title='План из заявки', moderator_request_abstract='Закрытая аннотация заявки',
        )
        foreign_work = Work.objects.create(owner=self.empty_student, division=self.second, is_current_for_student=True)
        WorkDraft.objects.create(work=foreign_work, title='Чужой раздел')
        reserved = Work.objects.create(owner=self.empty_student, division=self.division, draft_revision=1)
        WorkDraft.objects.create(work=reserved, research_year=timezone.localdate().year)
        response = self.client.get(self.url)
        for value in ('<table>', 'Имя', 'Почта', 'Название работы', 'Стадия',
                      self.empty_student.email, 'План из заявки', 'Из заявки', 'Пока нет работы'):
            self.assertContains(response, value)
        for secret in ('Закрытая аннотация заявки', 'Чужой раздел', self.foreign_student.email):
            self.assertNotContains(response, secret)

        work = Work.objects.create(owner=self.empty_student, division=self.division)
        WorkDraft.objects.create(work=work, title='Актуальный черновик', abstract='Приватная аннотация черновика')
        self.assertContains(self.client.get(self.url), 'План из заявки')
        author = Client()
        author.force_login(self.empty_student)
        self.assertRedirects(
            author.post(reverse('research:mark_current', args=[work.pk])),
            reverse('research:index'), fetch_redirect_response=False,
        )
        Work.objects.filter(pk=reserved.pk).update(updated_at=timezone.now())
        response = self.client.get(self.url)
        self.assertContains(response, 'Актуальный черновик')
        self.assertContains(response, '>Черновик</span>')
        self.assertNotContains(response, 'План из заявки')
        self.assertNotContains(response, 'Приватная аннотация черновика')
        self.assertNotContains(response, reverse('research:detail', args=[work.pk]))
        foreign_work.refresh_from_db()
        self.assertTrue(foreign_work.is_current_for_student)

        self.assertEqual(author.post(reverse('research:delete', args=[work.pk]), {
            'expected_status': Work.Status.DRAFT, 'expected_revision': work.draft_revision, 'confirm': 'on',
        }).status_code, 302)
        response = self.client.get(self.url)
        self.assertContains(response, 'План из заявки')
        self.assertContains(response, 'Пока нет работы')

    def test_only_the_owner_can_set_current_work_and_switch_on_submission(self):
        category = Section.objects.create(division=self.division, name='История', description='Описание')
        first = Work.objects.create(owner=self.empty_student, division=self.division, is_current_for_student=True)
        WorkDraft.objects.create(work=first, title='Первая работа')
        second = Work.objects.create(owner=self.empty_student, division=self.division)
        WorkDraft.objects.create(
            work=second, title='Вторая работа', abstract='Аннотация', keywords='история',
            research_year=timezone.localdate().year, section=category, body=text_document(),
        )
        endpoint = reverse('research:mark_current', args=[second.pk])
        self.assertEqual(self.client.post(endpoint).status_code, 403)
        outsider = Client()
        outsider.force_login(self.foreign_student)
        self.assertEqual(outsider.post(endpoint).status_code, 404)
        author = Client()
        author.force_login(self.empty_student)
        self.assertEqual(author.get(endpoint).status_code, 405)
        self.assertContains(author.get(reverse('research:index')), 'Текущая работа')
        self.assertContains(self.client.get(self.url), 'Первая работа')
        self.assertNotContains(self.client.get(self.url), 'Вторая работа')
        submit_url = reverse('research:submit', args=[second.pk])
        self.assertContains(author.get(submit_url), 'Выбираю эту работу текущей')
        self.assertEqual(author.post(submit_url, {'expected_revision': 0}).status_code, 200)
        self.assertTrue(Work.objects.get(pk=first.pk).is_current_for_student)
        self.assertEqual(author.post(submit_url, {'expected_revision': 0, 'confirm': 'on'}).status_code, 302)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertFalse(first.is_current_for_student)
        self.assertTrue(second.is_current_for_student)
        self.assertEqual(second.status, Work.Status.PENDING_REVIEW)
        self.assertContains(self.client.get(self.url), 'Вторая работа')
        self.assertNotContains(self.client.get(self.url), 'Первая работа')

    def test_work_stages_follow_the_active_division_topic_requirement(self):
        category = Section.objects.create(division=self.division, name='История', description='Описание')
        topic = Topic.objects.create(section=category, name='Источники', description='Описание')
        work = Work.objects.create(owner=self.empty_student, division=self.division, is_current_for_student=True)
        version = WorkVersion.objects.create(work=work, number=1, title='Отправленное название', section=category)
        with_topic = WorkVersion.objects.create(
            work=work, number=2, title='Название с темой', section=category, topic=topic,
        )
        WorkDraft.objects.create(work=work, title='Название после доработки', section=category)
        Work.objects.filter(pk=work.pk).update(status=Work.Status.CHANGES_REQUESTED, current_version=version)
        response = self.client.get(self.url)
        self.assertContains(response, '>На доработке</span>')
        self.assertContains(response, 'Название после доработки')

        Work.objects.filter(pk=work.pk).update(status=Work.Status.PENDING_REVIEW)
        response = self.client.get(self.url)
        self.assertContains(response, '>Нет темы</span>')
        self.assertContains(response, 'Отправленное название')
        self.assertContains(response, reverse('research:detail', args=[work.pk]))

        Work.objects.filter(pk=work.pk).update(current_version=with_topic)
        self.assertContains(self.client.get(self.url), '>Готово к публикации</span>')
        Topic.objects.filter(pk=topic.pk).update(is_active=False)
        self.assertContains(self.client.get(self.url), '>Нет темы</span>')
        Division.objects.filter(pk=self.division.pk).update(uses_topics=False)
        self.assertContains(self.client.get(self.url), '>Готово к публикации</span>')

        Work.objects.filter(pk=work.pk).update(
            status=Work.Status.PUBLISHED, published_version=with_topic, published_at=timezone.now(),
        )
        self.assertContains(self.client.get(self.url), '>Опубликована</span>')
