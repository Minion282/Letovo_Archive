"""Create a guarded, repeatable local demonstration through domain services."""
from copy import deepcopy
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone

from accounts.models import Membership, User
from accounts.services import assign_moderator, decide_application, request_moderator
from archive.models import ArchiveSettings, Bootstrap, Division, Section, Topic
from research.models import Work, WorkDraft
from research.services import save_draft, submit_work, decide_work

PASSWORD = 'Demo-Archive-2027!'
ARCHIVE_CODE = 'Letovo-Demo-2027-Archive'
DEMO_NAME = 'Архив исследований кафедры социально-гуманитарных наук Летово'
DEMO_MARKER = 'Локальная демонстрация seed_demo:v1.2.'
HUMANITIES_DIVISION = 'Социально-гуманитарные исследования'
SCIENCE_DIVISION = 'Естественно-научные исследования'
DIVISION_CODES = {
    HUMANITIES_DIVISION: 'Letovo-Demo-2027-Humanities',
    SCIENCE_DIVISION: 'Letovo-Demo-2027-Science',
}
DEMO_EMAILS = {'curator@example.test', 'moderator@example.test', 'moderator.science@example.test', 'student@example.test'}
MAIN_WORK_TITLE = 'Как школьный двор становится общественным пространством'
RETURNED_WORK_TITLE = 'Микроклимат учебного двора: план вымышленного наблюдения'


def demo_body(subject, stage=1):
    """Keep the author text useful in both the public reader and the editor."""
    return {
        'type': 'doc',
        'content': [
            {'type': 'heading', 'attrs': {'level': 2}, 'content': [{'type': 'text', 'text': subject}]},
            {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Все данные и имена в этой работе вымышлены. Материал предназначен для локальной демонстрации архива.'}]},
            {'type': 'heading', 'attrs': {'level': 3}, 'content': [{'type': 'text', 'text': 'Вопрос и метод'}]},
            {'type': 'paragraph', 'content': [{'type': 'text', 'text': f'Учебная модель включает 24 вымышленных наблюдения. Версия текста {stage}: сравниваем условия, фиксируем результаты и проверяем ограничения метода.'}]},
            {'type': 'bulletList', 'content': [
                {'type': 'listItem', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Сформулировать вопрос и описать наблюдаемые признаки.'}]}]},
                {'type': 'listItem', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Сравнить результаты и объяснить ограничения вымышленной выборки.'}]}]},
            ]},
            {'type': 'blockquote', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Пример показывает структуру исследования и не сообщает фактов о реальной школе.', 'marks': [{'type': 'italic'}]}]}]},
        ],
    }


def reviewed_body(body, identity, text):
    """Attach a private review note to an exact passage without changing it."""
    annotated = deepcopy(body)
    passage = annotated['content'][3]['content'][0]
    passage['marks'] = [{'type': 'comment', 'attrs': {'id': identity}}]
    return annotated, [{'id': identity, 'text': text, 'resolved': False}]


class Command(BaseCommand):
    help = 'Явно подготовить вымышленную демонстрацию Летово; только DEBUG=1 и DEMO_MODE=1.'

    def add_arguments(self, parser):
        parser.add_argument('--noinput', action='store_true', help='Явное согласие подготовить локальные вымышленные данные.')

    def handle(self, *args, **options):
        if not settings.DEBUG or not settings.DEMO_MODE:
            raise CommandError('Демонстрация разрешена только при DEBUG=1 и DEMO_MODE=1. Рабочие экземпляры не изменяются.')
        if not options['noinput']:
            raise CommandError('Для явного запуска добавьте --noinput. Команда предназначена для отдельного локального демо.')
        fixture_dir = Path(settings.BASE_DIR) / 'demo'
        for extension in ('pdf', 'docx', 'pptx'):
            if not (fixture_dir / f'fictional-research.{extension}').is_file():
                raise CommandError('Отсутствуют демонстрационные файлы. Восстановите каталог demo из исходного кода.')
        with transaction.atomic():
            try:
                bootstrap = Bootstrap.objects.select_for_update(of=('self',)).select_related('curator').get(pk=1)
            except Bootstrap.DoesNotExist:
                raise CommandError('Нет служебной записи первичной регистрации. Примените миграции; команда её не создаёт.')
            config = ArchiveSettings.objects.filter(pk=1).first()
            if bootstrap.closed_at or bootstrap.curator_id:
                if (bootstrap.closed_at and bootstrap.curator_id and bootstrap.curator.email == 'curator@example.test'
                        and config and config.name == DEMO_NAME and DEMO_MARKER in config.about
                        and DEMO_EMAILS <= set(User.objects.values_list('email', flat=True))):
                    self.stdout.write('Демонстрация V1.2 уже подготовлена. Существующие пароли, коды подразделений, пользователи, работы и решения не изменены.')
                    return
                raise CommandError('Регистрация куратора уже использована. Существующий архив не изменён. Для демо V1.2 создайте отдельный проект Compose с новой базой и томами.')
            if (User.objects.exists() or ArchiveSettings.objects.exists() or Work.objects.exists()
                    or Division.objects.exists() or Section.objects.exists() or Topic.objects.exists() or Membership.objects.exists()):
                raise CommandError('Экземпляр содержит данные. Для демо требуется отдельный пустой экземпляр; удаление данных не выполняется.')
            curator = User.objects.create_user('curator@example.test', PASSWORD, full_name='Анна Примерова', role=User.Role.CURATOR)
            bootstrap.curator = curator
            bootstrap.closed_at = timezone.now()
            bootstrap.save(update_fields=['curator', 'closed_at'])
            config = ArchiveSettings(
                name=DEMO_NAME,
                organization='Летово',
                description='Ученические исследования о человеке, обществе и природе. Учимся задавать вопросы, проверять гипотезы и делиться открытиями.',
                about=f'{DEMO_MARKER}\n\nДва вымышленных подразделения объединяют исследования и проекты учеников. В каждом подразделении у ученика свой одобренный модератор. Текст работы можно подготовить прямо в редакторе, а замечания привязываются к выделениям.\n\nВсе имена, материалы, наблюдения и результаты в этом экземпляре вымышлены. Они предназначены только для локальной проверки приложения и не описывают реальных людей, подразделения или исследования Летово.',
                theme='forest', registration_open=True,
            )
            config.set_registration_code(ARCHIVE_CODE)
            config.save(force_insert=True)

            humanities = Division(name=HUMANITIES_DIVISION, description='Вымышленное подразделение для учебных исследований человека, культуры и общества.')
            humanities.set_registration_code(DIVISION_CODES[HUMANITIES_DIVISION])
            humanities.save()
            science = Division(name=SCIENCE_DIVISION, description='Вымышленное подразделение для безопасных учебных моделей наблюдений за природной средой.')
            science.set_registration_code(DIVISION_CODES[SCIENCE_DIVISION])
            science.save()
            social = Section.objects.create(division=humanities, name='Общество и человек', description='Категория вымышленных исследований повседневной жизни и общественных пространств.')
            history = Section.objects.create(division=humanities, name='История и культура', description='Категория учебных проектов о памяти, культурных практиках и работе с источниками.')
            nature = Section.objects.create(division=science, name='Окружающая среда', description='Категория вымышленных наблюдений за условиями среды и ограничениями измерений.')
            urban = Topic.objects.create(section=social, name='Город и сообщество', description='Вымышленные вопросы о совместной работе и общении в школьном пространстве.')
            memory = Topic.objects.create(section=history, name='Историческая память', description='Учебные методы изучения источников и сохранения памяти сообщества.')
            climate = Topic.objects.create(section=nature, name='Микроклимат и наблюдение', description='Планирование вымышленных измерений температуры и сравнение условий наблюдения.')

            moderator = User.objects.create_user('moderator@example.test', PASSWORD, full_name='Михаил Демонстрационный', role=User.Role.MODERATOR)
            science_moderator = User.objects.create_user('moderator.science@example.test', PASSWORD, full_name='Елена Примерная', role=User.Role.MODERATOR)
            student = User.objects.create_user('student@example.test', PASSWORD, full_name='Алексей Учебный', school_class='10А', role=User.Role.STUDENT)
            for division, assigned in ((humanities, moderator), (science, science_moderator)):
                Membership.objects.create(user=assigned, division=division)
                Membership.objects.create(user=student, division=division)
                decide_application(curator, assigned.pk, User.ModeratorStatus.APPROVED, 'Вымышленный модератор одобрен только в этом подразделении для локальной демонстрации.', division_id=division.pk)
                request_moderator(student, division.pk, title='Учебное исследование', abstract='Вымышленный пример заявки на назначение модератора.')
                assign_moderator(curator, student.pk, assigned.pk, division_id=division.pk)

            def draft(owner, title, extension, section, topic, kind='RESEARCH', work=None, stage=1):
                data = {
                    'division': section.division, 'title': title, 'research_year': timezone.localdate().year,
                    'abstract': 'Вымышленное исследование рассматривает школьную среду и способы наблюдения. На примере 24 придуманных наблюдений показаны вопрос, метод, результаты и ограничения. Все данные созданы для локальной демонстрации.',
                    'keywords': 'учебное исследование, школьная среда, наблюдение',
                    'kind': kind, 'section': section, 'topic': topic,
                    'public_author': '', 'body': demo_body(title, stage),
                }
                if extension:
                    path = fixture_dir / f'fictional-research.{extension}'
                    data['main_file'] = SimpleUploadedFile(path.name, path.read_bytes(), content_type='application/octet-stream')
                if work:
                    data['annotations'] = [dict(item, resolved=True) for item in WorkDraft.objects.get(work=work).annotations]
                return save_draft(owner, work.pk if work else None, data, expected_revision=work.draft_revision if work else 0)

            work = draft(student, MAIN_WORK_TITLE, 'pptx', social, urban)
            work = submit_work(student, work.pk, work.draft_revision, True)
            body, notes = reviewed_body(work.current_version.body, 'a795b5ab-716c-4edc-80db-c03017eda001', 'Уточните, какие признаки фиксировались в каждом вымышленном наблюдении.')
            work = decide_work(moderator, work.pk, work.current_version_id, 'CHANGES_REQUESTED', 'Добавьте описание метода наблюдения и обозначьте вымышленный характер данных.', True, annotated_body=body, annotations=notes)
            work = draft(student, MAIN_WORK_TITLE, 'docx', social, urban, work=work, stage=2)
            work = submit_work(student, work.pk, work.draft_revision, True)
            body, notes = reviewed_body(work.current_version.body, 'a795b5ab-716c-4edc-80db-c03017eda002', 'Объясните, почему такая небольшая вымышленная выборка ограничивает выводы.')
            work = decide_work(moderator, work.pk, work.current_version_id, 'CHANGES_REQUESTED', 'Уточните ограничения выборки перед публикацией.', True, annotated_body=body, annotations=notes)
            work = draft(student, MAIN_WORK_TITLE, 'pdf', social, urban, work=work, stage=3)
            work = submit_work(student, work.pk, work.draft_revision, True)
            decide_work(moderator, work.pk, work.current_version_id, 'APPROVED', 'Демонстрационная версия проверена и разрешена к публикации.', True, review_topic=urban)
            direct = draft(curator, 'Карта памяти: как изучать историю школьного сообщества', 'pptx', history, memory, kind='PROJECT')
            submit_work(curator, direct.pk, direct.draft_revision, True)
            direct = draft(curator, 'Дневник исследования: от вопроса к аргументу', 'docx', social, urban)
            submit_work(curator, direct.pk, direct.draft_revision, True)

            returned = draft(student, RETURNED_WORK_TITLE, None, nature, climate)
            returned = submit_work(student, returned.pk, returned.draft_revision, True)
            body, notes = reviewed_body(returned.current_version.body, 'a795b5ab-716c-4edc-80db-c03017eda003', 'Укажите время вымышленных измерений и объясните, как сравниваются условия разных наблюдений.')
            decide_work(science_moderator, returned.pk, returned.current_version_id, 'CHANGES_REQUESTED', 'Уточните план измерений в отмеченном фрагменте текста. Исходная проверенная версия и замечание сохраняются.', True, annotated_body=body, annotations=notes)
        self.stdout.write(self.style.SUCCESS('Локальная демонстрация V1.2 подготовлена: 2 вымышленных подразделения, 3 публикации, текстовая работа на доработке с замечанием к выделению.'))
        self.stdout.write('Пользователи и демонстрационные пароли описаны в demo/README.md. Пароли и коды в журнал не выводятся.')
