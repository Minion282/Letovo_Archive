"""Bound multipart file traffic before any upload reaches disk or a decoder.

The ordinary Django DATA_UPLOAD_MAX_MEMORY_SIZE limit excludes file bytes.
This first handler counts all file chunks in one request, including files in
unexpected fields. A declared request length is only an early rejection hint;
the streamed counter is authoritative and cannot be reset by another file.
"""
from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.core.files.uploadhandler import FileUploadHandler


class BoundedAggregateUploadHandler(FileUploadHandler):
    chunk_size = 64 * 1024

    def __init__(self, request=None):
        super().__init__(request)
        self.received_bytes = 0
        self.maximum_bytes = settings.MAX_UPLOAD_BYTES + 1024 * 1024

    def handle_raw_input(self, input_data, META, content_length, boundary, encoding=None):
        if content_length is not None and content_length > self.maximum_bytes:
            raise RequestDataTooBig('Превышен допустимый общий размер загрузки.')

    def receive_data_chunk(self, raw_data, start):
        self.received_bytes += len(raw_data)
        if self.received_bytes > self.maximum_bytes:
            raise RequestDataTooBig('Превышен допустимый общий размер загрузки.')
        return raw_data

    def file_complete(self, file_size):
        # Subsequent standard handlers retain and store the approved bytes.
        return None
