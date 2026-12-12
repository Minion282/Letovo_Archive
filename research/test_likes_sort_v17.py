"""Popularity is applied to the entire scoped result, before pagination."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from archive.models import ArchiveSettings, Section
from config.test_helpers import division_fixture
from .likes import with_likes, order_by_likes
from .likes_models import WorkLike
from .models import Work, WorkDraft, WorkVersion


class PopularityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.curator = User.objects.create_user('like-curator@example.test', 'Sorting-2847!', role='CURATOR', full_name='Куратор')
        cls.moderator = User.objects.create_user('like-moderator@example.test', 'Sorting-2847!', role='MODERATOR', full_name='Модератор', moderator_status='APPROVED')
        cls.student = User.objects.create_user('like-student@example.test', 'Sorting-2847!', role='STUDENT', full_name='Ученик', assigned_moderator=cls.moderator)
        ArchiveSettings.objects.create(name='Архив', description='Описание архива', registration_code_hash='unused')
        cls.division = division_fixture()
        cls.category = Section.objects.create(division=cls.division, name='Исследования', description='Описание категории')
        voters = [User.objects.create_user(f'like-voter{number}@example.test', None, full_name=f'Читатель {number}') for number in range(16)]
        cls.works = []
        for number in range(17):
            work = Work.objects.create(owner=cls.student, division=cls.division)
            data = {'title': f'Общее исследование {number}', 'abstract': 'Общая аннотация', 'section': cls.category, 'research_year': 2024}
            WorkDraft.objects.create(work=work, **data)
            version = WorkVersion.objects.create(work=work, number=1, **data)
            Work.objects.filter(pk=work.pk).update(status='PUBLISHED', current_version=version, published_version=version, published_at=timezone.now())
            WorkLike.objects.bulk_create([WorkLike(work=work, user=user) for user in voters[:number]])
            cls.works.append(work)

    def ids(self, response, key='page_obj'):
        return [work.pk for work in response.context[key]]

    def test_catalog_orders_all_results_before_paginating_and_preserves_filters(self):
        url = reverse('archive:catalog')
        response = self.client.get(url, {'q': 'Общее', 'division': self.division.pk, 'sort': 'likes_asc'})
        self.assertEqual(self.ids(response), [work.pk for work in self.works[:12]])
        self.assertContains(response, 'sort=likes_asc')
        self.assertContains(response, 'q=%D0%9E%D0%B1%D1%89%D0%B5%D0%B5')
        self.assertEqual(response.context['page_obj'].paginator.count, len(self.works))
        response = self.client.get(url, {'sort': 'likes_desc'})
        self.assertEqual(self.ids(response), [work.pk for work in reversed(self.works[-12:])])
        response = self.client.get(url, {'sort': 'likes_asc', 'page': 2})
        self.assertEqual(self.ids(response), [work.pk for work in self.works[12:]])
        default = self.client.get(url, {'sort': 'untrusted-order'})
        self.assertEqual(self.ids(default), [work.pk for work in reversed(self.works[-12:])])

    def test_home_and_division_share_count_order_and_guest_signin_offer(self):
        for name, args, limit in [('archive:home', [], 15), ('archive:division_detail', [self.division.pk], 6)]:
            with self.subTest(name=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(response.context['publication_count'], len(self.works))
                self.assertEqual(self.ids(response, 'recent_works'), [work.pk for work in reversed(self.works[-limit:])])
                self.assertContains(response, 'Войдите, чтобы поставить лайк.')
                self.assertContains(response, 'Зарегистрироваться как читатель')
                self.assertContains(response, 'work-likes.js')
                ascending = self.client.get(reverse(name, args=args), {'sort': 'likes_asc'})
                self.assertEqual(self.ids(ascending, 'recent_works'), [work.pk for work in self.works[:limit]])

    def test_private_cabinet_sorts_every_role_and_keeps_sort_in_tabs(self):
        for user in (self.student, self.moderator, self.curator):
            self.client.force_login(user)
            response = self.client.get(reverse('research:index'), {'view': 'all', 'sort': 'likes_asc', 'q': 'Общее'})
            self.assertEqual(self.ids(response), [work.pk for work in self.works[:12]])
            self.assertTrue(all('sort=likes_asc' in tab['query'] for tab in response.context['work_tabs']))
            self.assertIn('sort=likes_asc', response.context['querystring'])
            self.assertContains(response, 'name="sort"')

    def test_private_or_withdrawn_works_show_counts_without_like_action(self):
        most_liked = self.works[-1]
        Work.objects.filter(pk=most_liked.pk).update(status='WITHDRAWN')
        self.client.force_login(self.student)
        response = self.client.get(reverse('research:index'), {'view': 'all'})
        row = next(work for work in response.context['page_obj'] if work.pk == most_liked.pk)
        self.assertEqual(row.like_count, len(self.works) - 1)
        self.assertFalse(row.like_allowed)
        self.assertNotContains(response, reverse('research:work_like', args=[most_liked.pk]))
        self.assertNotIn(most_liked.pk, self.ids(self.client.get(reverse('archive:catalog'))))

    def test_viewer_state_same_on_card_and_public_detail_without_technical_copy(self):
        work = self.works[0]
        WorkLike.objects.create(work=work, user=self.student)
        self.client.force_login(self.student)
        catalog = self.client.get(reverse('archive:catalog'), {'sort': 'likes_asc'})
        row = next(item for item in catalog.context['page_obj'] if item.pk == work.pk)
        self.assertTrue(row.viewer_liked)
        self.assertEqual(row.like_count, 1)
        detail = self.client.get(reverse('research:public_detail', args=[work.pk]))
        self.assertEqual(detail.context['work'].like_count, 1)
        self.assertTrue(detail.context['work'].viewer_liked)
        self.assertContains(detail, 'aria-pressed="true"')
        self.assertNotContains(detail, 'MIT')

    def test_ties_have_a_deterministic_order_for_private_and_public_sets(self):
        WorkLike.objects.all().delete()
        a = list(order_by_likes(with_likes(Work.objects.all())).values_list('pk', flat=True))
        b = list(order_by_likes(with_likes(Work.objects.all()), 'likes_asc').values_list('pk', flat=True))
        self.assertEqual(a, b)
        self.assertEqual(len(set(a)), len(self.works))

