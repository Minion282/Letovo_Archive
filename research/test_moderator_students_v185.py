from django.test import TestCase
from django.urls import reverse
from accounts.models import Membership, User
from archive.models import ArchiveSettings, Division
from research.models import Work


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
