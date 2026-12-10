"""Every stored upload type participates in backup audits and orphan cleanup."""


def referenced_file_fields():
    from archive.models import ArchiveSettings
    from .models import WorkDraft, WorkVersion, WorkImage, WorkAttachment
    return ((WorkDraft, 'main_file'), (WorkVersion, 'main_file'),
            (WorkImage, 'image'), (WorkAttachment, 'file'), (ArchiveSettings, 'logo'))
