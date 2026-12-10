"""The rich editor's Markdown structures stay inside the closed document schema."""
from copy import deepcopy
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from .document import clean_document, render_document, validate_review


def paragraph(text):
    return {'type':'paragraph','content':[{'type':'text','text':text}]}


class MarkdownSchemaTests(SimpleTestCase):
    def body(self):
        return {'type':'doc','content':[
            {'type':'heading','attrs':{'level':6},'content':[{'type':'text','text':'Подзаголовок'}]},
            paragraph('Обычный текст'),
            {'type':'codeBlock','attrs':{'language':'python'},'content':[{'type':'text','text':'<script>alert(1)</script>\nprint("Пример")'}]},
            {'type':'paragraph','content':[{'type':'text','text':'x < y','marks':[{'type':'code'}]}]},
            {'type':'taskList','content':[{'type':'taskItem','attrs':{'checked':True},'content':[paragraph('Проверить данные')]}]},
            {'type':'table','content':[{'type':'tableRow','content':[
                {'type':'tableHeader','attrs':{'colspan':1,'rowspan':1,'colwidth':None},'content':[paragraph('Показатель')]},
                {'type':'tableCell','attrs':{'colspan':1,'rowspan':1},'content':[paragraph('Значение')]}]}]},
        ]}

    def test_markdown_round_trip_and_escaped_rendering(self):
        body=clean_document(self.body())
        self.assertEqual(body,clean_document(body))
        self.assertEqual(validate_review(body,[],body)[0],body)
        html=str(render_document(body))
        for fragment in ('<h6>','<pre>','language-python','&lt;script&gt;','<code>x &lt; y</code>','<table ','<tbody>','<th ','<td ','data-checked="true"'):
            self.assertIn(fragment,html)
        self.assertNotIn('<script>',html)

    def test_wrong_attributes_or_topology_are_rejected(self):
        cases=[{'type':'codeBlock','attrs':{'language':'python" onclick="evil'},'content':[]},
               {'type':'tableRow','content':[]},
               {'type':'taskItem','attrs':{'checked':'on'},'content':[paragraph('a')]},
               {'type':'table','content':[paragraph('a')]},
               {'type':'codeBlock','content':[paragraph('a')]},
               {'type':'table','content':[{'type':'tableRow','content':[{'type':'tableCell','attrs':{'colspan':0},'content':[paragraph('a')]}]}]}]
        for node in cases:
            with self.subTest(node=node),self.assertRaises(ValidationError):clean_document({'type':'doc','content':[node]})
        with self.assertRaises(ValidationError):clean_document({'type':'doc','content':[{'type':'html','text':'<script>evil()</script>'}]})

    def test_table_cell_limit_and_review_formatting_guard(self):
        cell={'type':'tableCell','content':[paragraph('a')]}
        with self.assertRaises(ValidationError):clean_document({'type':'doc','content':[{'type':'table','content':[{'type':'tableRow','content':[deepcopy(cell) for _ in range(401)]}]}]})
        original=clean_document(self.body());changed=deepcopy(original);changed['content'][4]['content'][0]['attrs']['checked']=False
        with self.assertRaises(ValidationError):validate_review(changed,[],original)

    def test_one_comment_can_target_separated_passages_without_marking_gap(self):
        source={'type':'doc','content':[paragraph('Первый'),paragraph('Не выделено'),paragraph('Последний')]}
        review=deepcopy(source);identity=str(uuid4());mark={'type':'comment','attrs':{'id':identity}}
        review['content'][0]['content'][0]['marks']=[mark];review['content'][2]['content'][0]['marks']=[mark]
        notes=[{'id':identity,'text':'Одно замечание к двум фрагментам','resolved':False}]
        clean,comments=validate_review(review,notes,source)
        self.assertEqual(comments,notes)
        self.assertNotIn('marks',clean['content'][1]['content'][0])
        self.assertEqual(clean['content'][0]['content'][0]['marks'],clean['content'][2]['content'][0]['marks'])

    def test_real_tiptap_table_alignment_defaults_and_safe_markdown_alignment(self):
        source=self.body()
        cells=source['content'][5]['content'][0]['content']
        for cell in cells:cell.setdefault('attrs',{})['align']=None
        original=clean_document(source)
        self.assertNotIn('align',original['content'][5]['content'][0]['content'][0]['attrs'])
        self.assertEqual(validate_review(source,[],original)[0],original)
        cells[0]['attrs']['align']='right'
        self.assertIn('text-align:right;',str(render_document(source)))
        for invalid in ['left;position:fixed',True,[],{}]:
            cells[0]['attrs']['align']=invalid
            with self.subTest(value=invalid),self.assertRaises(ValidationError):clean_document(source)
