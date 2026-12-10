from django import forms


class AttachmentUploadForm(forms.Form):
    file = forms.FileField(label='Дополнительный материал')


class CoverUploadForm(forms.Form):
    image = forms.FileField(label='Фотография карточки')
