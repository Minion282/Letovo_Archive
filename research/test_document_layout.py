"""Closed image-layout schema and immutable review compatibility."""
from copy import deepcopy
from unittest.mock import patch
from uuid import UUID

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from .document import clean_document, render_document, validate_review


class ImageLayoutTests(SimpleTestCase):
    image_id = '7998bd48-2564-4318-8b28-839682679fe6'
    work_id = UUID('5b180604-c395-4cba-a2cb-397370e95345')

    def setUp(self):
        # Image ownership is covered by integration tests; isolate layout parsing here.
        lookup = patch('research.models.WorkImage.objects.filter')
        lookup.start().return_value.values_list.return_value = [UUID(self.image_id)]
        self.addCleanup(lookup.stop)

    def body(self, **attrs):
        return {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [
            {'type': 'image', 'attrs': {'id': self.image_id, **attrs}},
            {'type': 'text', 'text': 'Пояснение к иллюстрации.'},
        ]}]}

    def test_legacy_client_null_layout_does_not_change_review_body(self):
        source = self.body(float='right', width=240)
        client = deepcopy(source)
        client['content'][0]['content'][0]['attrs'].update(layout=None, commentIds=[], alt='', title='')
        self.assertEqual(clean_document(source, work=self.work_id), clean_document(client, work=self.work_id))
        reviewed, comments = validate_review(client, [], source, work=self.work_id)
        self.assertEqual(reviewed, clean_document(source, work=self.work_id))
        self.assertEqual(comments, [])
        self.assertNotIn('layout', reviewed['content'][0]['content'][0]['attrs'])

    def test_explicit_layout_round_trip_and_rendering(self):
        for layout, floating in [('wrap', 'left'), ('wrap', 'right'), ('block', None)]:
            with self.subTest(layout=layout, floating=floating):
                source = self.body(layout=layout, float=floating, width=240)
                clean = clean_document(source, work=self.work_id)
                self.assertEqual(clean_document(clean, work=self.work_id), clean)
                self.assertEqual(clean['content'][0]['content'][0]['attrs']['layout'], layout)
                html = str(render_document(clean, work=self.work_id))
                self.assertIn(f'data-image-layout="{layout}"', html)
                self.assertIn(f'image-layout-{layout}', html)
                self.assertIn('width:240px', html)
                if floating:
                    self.assertIn(f'float-{floating}', html)
                else:
                    self.assertNotIn('float-left', html)
                    self.assertNotIn('float-right', html)

    def test_layout_is_closed_and_cannot_modify_review_formatting(self):
        for invalid in ['inline', 'wrap;position:fixed', '', True, 3, [], {}]:
            with self.subTest(value=invalid), self.assertRaises(ValidationError):
                clean_document(self.body(layout=invalid))
        with self.assertRaises(ValidationError):
            validate_review(self.body(layout='block'), [], self.body(layout='wrap', float='left'), work=self.work_id)


class OrderedListLayoutTests(SimpleTestCase):
    def test_local_numbering_preserves_start_type_and_review_json(self):
        paragraph = {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Пункт'}]}
        for start in (1, 3, 99999):
            for numbering in (None, 'a', 'I'):
                with self.subTest(start=start, numbering=numbering):
                    attrs = {'start': start}
                    if numbering:
                        attrs['type'] = numbering
                    body = clean_document({'type': 'doc', 'content': [{'type': 'orderedList', 'attrs': attrs, 'content': [
                        {'type': 'listItem', 'content': [deepcopy(paragraph), {'type': 'orderedList', 'attrs': {'start': 1}, 'content': [
                            {'type': 'listItem', 'content': [deepcopy(paragraph)]},
                        ]}]},
                    ]}]})
                    snapshot = deepcopy(body)
                    html = str(render_document(body))
                    self.assertIn(f'start="{start}"', html)
                    self.assertIn(f'counter-reset: document-list {start - 1};', html)
                    self.assertIn('counter-reset: document-list 0;', html)
                    if numbering:
                        self.assertIn(f'type="{numbering}"', html)
                    self.assertEqual(body, snapshot)
                    self.assertEqual(validate_review(body, [], snapshot)[0], snapshot)
