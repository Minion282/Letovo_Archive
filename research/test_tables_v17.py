from copy import deepcopy
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from .document import clean_document, render_document, validate_review


def table_body(rows=2, columns=3, attrs=None):
    return {'type':'doc','content':[{'type':'table','attrs':attrs or {},'content':[
        {'type':'tableRow','content':[{'type':'tableHeader' if row == 0 else 'tableCell',
         'attrs':{'colspan':1,'rowspan':1,'colwidth':[100 + col * 50]},
         'content':[{'type':'paragraph','content':[{'type':'text','text':f'{row}:{col}'}]}]}
         for col in range(columns)]} for row in range(rows)]}]}


class TableAndListV17Tests(SimpleTestCase):
    def test_table_width_alignment_and_column_widths_round_trip(self):
        for attrs in ({'width':70,'widthUnit':'%','align':'center'},
                      {'width':600,'widthUnit':'px','align':'right'}):
            with self.subTest(attrs=attrs):
                body=clean_document(table_body(attrs=attrs))
                self.assertEqual(body,clean_document(body))
                self.assertEqual(validate_review(body,[],body)[0],body)
                html=str(render_document(body))
                self.assertIn('width:450px;',html)
                self.assertIn(f'data-table-align="{attrs["align"]}"',html)
                self.assertIn('<colgroup><col style="width:100px">',html)
                self.assertIn('0:0',html)

    def test_old_tiptap_defaults_and_merged_cells_survive(self):
        body=table_body(2,2,{'width':None,'widthUnit':None,'align':None})
        cells=body['content'][0]['content']
        cells[0]['content'][0]['attrs'].update(colspan=2,colwidth=[100,150])
        cells[0]['content'].pop()
        cleaned=clean_document(body)
        self.assertNotIn('attrs',cleaned['content'][0])
        self.assertEqual(cleaned,clean_document(cleaned))

    def test_numbering_all_types_and_start_are_preserved(self):
        for kind in ('1','a','A','i','I'):
            node={'type':'orderedList','attrs':{'type':kind,'start':4},'content':[{'type':'listItem','content':[{'type':'paragraph','content':[{'type':'text','text':'Пункт'}]}]}]}
            body=clean_document({'type':'doc','content':[node]})
            html=str(render_document(body))
            self.assertIn(f'type="{kind}"',html)
            self.assertIn('start="4"',html)
            self.assertEqual(validate_review(body,[],body)[0],body)

    def test_ragged_overlap_and_out_of_bounds_spans_are_rejected(self):
        for variant in ('ragged','rowspan','columns','rows'):
            body=table_body(21 if variant=='rows' else 2,21 if variant=='columns' else 3)
            if variant=='ragged':body['content'][0]['content'][1]['content'].pop()
            if variant=='rowspan':body['content'][0]['content'][0]['content'][0]['attrs']['rowspan']=3
            with self.subTest(variant=variant),self.assertRaises(ValidationError):clean_document(body)
