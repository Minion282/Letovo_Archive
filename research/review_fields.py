"""Closed, persistent review anchors for metadata and supplementary files."""
from uuid import UUID
from django.core.exceptions import ValidationError

NEW_COMMENT_FIELDS = ('title', 'abstract')

FIELD_LABELS = {'title':'Название','abstract':'Аннотация','kind':'Тип работы','research_year':'Год работы','section':'Категория','topic':'Тема','keywords':'Ключевые слова','main_file':'Основной файл'}


def clean_metadata_comments(value, source=None):
    if value == {} or value is None:
        value = []
    if not isinstance(value, list):
        raise ValidationError('Не удалось прочитать замечания. Обновите страницу; введённые комментарии можно сохранить повторно.')
    if len(value)>100:
        raise ValidationError('В одной проверке слишком много замечаний (больше 100). Объедините замечания к одному полю в общий комментарий.')
    allowed=set(FIELD_LABELS)
    if source is not None:
        allowed.update('attachment:'+str(identity) for identity in getattr(source,'attachments',[]) or [])
    result=[];seen=set()
    for item in value:
        if not isinstance(item,dict) or set(item)-{'id','field','text','resolved'}:
            raise ValidationError('Некорректное замечание к полю.')
        try:identity=str(UUID(str(item.get('id',''))))
        except (ValueError,TypeError,AttributeError):raise ValidationError('Некорректный идентификатор замечания.')
        field=item.get('field');text=item.get('text');resolved=item.get('resolved',False)
        if not isinstance(field,str):
            raise ValidationError('Некорректная привязка замечания к полю.')
        attachment=False
        if isinstance(field,str) and field.startswith('attachment:'):
            try:attachment=str(UUID(field.split(':',1)[1]))==field.split(':',1)[1]
            except (ValueError,AttributeError):pass
        if field not in allowed and not (source is None and attachment):
            raise ValidationError('Замечание относится к недоступному полю или материалу.')
        if identity in seen or not isinstance(text,str) or not text.strip() or len(text)>3000 or type(resolved) is not bool:
            raise ValidationError('Некорректное или повторяющееся замечание.')
        if any(ord(char)<32 and char not in '\n\r\t' for char in text):
            raise ValidationError('Замечание содержит недопустимые символы.')
        seen.add(identity);result.append({'id':identity,'field':field,'text':text.strip(),'resolved':resolved})
    return result


def clean_new_metadata_comments(value, source=None):
    """New reviews have a smaller policy; historical notes remain immutable."""
    comments = clean_metadata_comments(value, source)
    for note in comments:
        if note['field'] not in NEW_COMMENT_FIELDS and not note['field'].startswith('attachment:'):
            raise ValidationError('Замечания можно оставлять к названию, аннотации и дополнительным материалам. Остальные поля можно отредактировать.')
    return comments


def correction_metadata_comments(current,incoming):
    current=clean_metadata_comments(current or []);incoming=clean_metadata_comments(incoming or [])
    previous={item['id']:item for item in current}
    if set(previous)!={item['id'] for item in incoming}:
        raise ValidationError('Список замечаний к полям изменился. Обновите страницу.')
    for item in incoming:
        old=previous[item['id']]
        if item['field']!=old['field'] or item['text']!=old['text'] or (old['resolved'] and not item['resolved']):
            raise ValidationError('Текст и привязка замечаний сохраняются в истории проверки.')
    return incoming


def comment_rows(comments, source=None):
    rows=[]
    filenames={}
    if source is not None:
        from .assets_models import WorkAttachment
        filenames={'attachment:'+str(item.pk):item.original_name for item in WorkAttachment.objects.filter(work_id=source.work_id)}
    for item in clean_metadata_comments(comments or []):
        rows.append(dict(item,label=FIELD_LABELS.get(item['field'],'Дополнительный материал: '+filenames.get(item['field'],item['field'].split(':')[-1][:8]))))
    return rows
