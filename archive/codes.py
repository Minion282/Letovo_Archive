"""Authenticated storage for curator-readable invitation codes.

The salted, domain-separated key follows SECRET_KEY. A changed key or tampered
ciphertext makes the old code unavailable; it never rotates a working hash.
"""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _cipher():
    key = hashlib.sha256(b'ivr:invitation-code:v1\0' + settings.SECRET_KEY.encode('utf-8')).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_code(value):
    return _cipher().encrypt(value.encode('utf-8')).decode('ascii')


def decrypt_code(value):
    if not value:
        return None
    try:
        return _cipher().decrypt(value.encode('ascii')).decode('utf-8')
    except (InvalidToken, UnicodeError, ValueError, TypeError):
        return None


def remember_valid_code(instance, value):
    """Store a verified code without changing its hash or winning over rotation."""
    if not instance.pk:
        return
    encrypted = encrypt_code(value)
    updated = type(instance).objects.filter(
        pk=instance.pk, registration_code_hash=instance.registration_code_hash,
        encrypted_registration_code=instance.encrypted_registration_code,
    ).update(encrypted_registration_code=encrypted)
    if updated:
        instance.encrypted_registration_code = encrypted
