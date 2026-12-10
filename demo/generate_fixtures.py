"""Regenerate the fictional, valid local upload examples without network access."""
from pathlib import Path

from docx import Document
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

TARGET = Path(__file__).resolve().parent


def create_fixtures():
    document = Document()
    document.add_heading('Школьный двор как общественное пространство', 0)
    document.add_paragraph('Вымышленный пример исследования для локальной демонстрации архива. Все имена, наблюдения и результаты придуманы.')
    document.add_heading('Исследовательский вопрос', level=1)
    document.add_paragraph('Как организация мест для совместной работы влияет на общение учеников в школе города N?')
    document.add_heading('Метод и результаты', level=1)
    document.add_paragraph('В модели проведены 24 вымышленных наблюдения. Ученики чаще выбирали места с удобными столами. Это демонстрационный результат, а не фактическое исследование.')
    document.add_heading('Ограничения', level=1)
    document.add_paragraph('Небольшая вымышленная выборка не позволяет делать выводы о реальной школе. Материал предназначен только для проверки загрузки и скачивания DOCX.')
    document.save(TARGET / 'fictional-research.docx')

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[0])
    slide.shapes.title.text = 'Школьный двор и общественное пространство'
    slide.placeholders[1].text = 'Вымышленное исследование · локальная демонстрация архива Летово'
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = 'Вопрос и метод'
    slide.placeholders[1].text = 'Как пространство помогает совместной работе?\n24 придуманных наблюдения в школе города N.\nВсе имена и данные вымышлены.'
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = 'Пример результата и ограничения'
    slide.placeholders[1].text = 'Удобные столы выбирали чаще.\nВывод иллюстрирует структуру проекта и не описывает реальную школу.\nФайл предназначен для проверки загрузки PPTX.'
    presentation.save(TARGET / 'fictional-research.pptx')

    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
    lines = [
        'Fictional school research: shared spaces',
        'Local Letovo archive demonstration. All data are invented.',
        'Question: how can a school yard encourage collaboration?',
        'Method: 24 fictional observations in an imaginary school.',
        'Example result: students preferred comfortable shared tables.',
        'Limitations: fictional sample; no claims about a real school.',
        'This PDF is supplied for upload and download acceptance checks.',
    ]
    instructions = ['BT /F1 13 Tf 45 790 Td 21 TL']
    for line in lines:
        instructions.append(f'({line}) Tj T*')
    instructions.append('ET')
    stream = DecodedStreamObject()
    stream.set_data('\n'.join(instructions).encode('ascii'))
    page[NameObject('/Contents')] = writer._add_object(stream)
    writer.add_metadata({'/Title': 'Fictional school research', '/Author': 'Fictional demo author', '/Subject': 'Local archive demonstration only'})
    with (TARGET / 'fictional-research.pdf').open('wb') as handle:
        writer.write(handle)


if __name__ == '__main__':
    create_fixtures()
