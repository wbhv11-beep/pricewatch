"""security.py - encrypts the Google refresh token before it is saved in the database."""
import base64
import hashlib
from cryptography.fernet import Fernet
from . import config


def _fernet():
    key = config.TOKEN_ENCRYPTION_KEY
    if not key:  # development fallback: derive a key from SECRET_KEY
        key = base64.urlsafe_b64encode(hashlib.sha256(config.SECRET_KEY.encode()).digest()).decode()
    return Fernet(key.encode())


def encrypt(text):
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token):
    return _fernet().decrypt(token.encode()).decode()
