"""Optional single-instance credential store for the isolated review app."""
import base64
from contextlib import closing
import hashlib
from pathlib import Path
import secrets
import sqlite3

CONTEXT = b'linjing-collect.app.workbuddy.host/deepseek/v1'
LIMIT = 100


def cipher(password, salt):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    derived = hashlib.pbkdf2_hmac('sha256', password.encode('ascii'), salt, 600000, 32)
    return AESGCM(derived)


def seal(password, key):
    if not key.startswith('sk-') or not 20 <= len(key) <= 200 or not key.isascii() or not key.isprintable() or ' ' in key:
        raise ValueError('invalid credential format')
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    return base64.b64encode(salt + nonce + cipher(password, salt).encrypt(
        nonce, key.encode('ascii'), CONTEXT)).decode('ascii')


def unseal(password, packet):
    from cryptography.exceptions import InvalidTag
    data = base64.b64decode(packet, validate=True)
    if not 64 <= len(data) <= 244:
        raise ValueError()
    try:
        return cipher(password, data[:16]).decrypt(data[16:28], data[28:], CONTEXT).decode('ascii')
    except InvalidTag:
        raise ValueError() from None


def model_endpoint_status():
    from http.client import HTTPSConnection, HTTPException
    import ssl
    # No authentication, no prompt, no redirects, no third-party URL input.
    try:
        with closing(HTTPSConnection('api.deepseek.com', timeout=5,
                                     context=ssl.create_default_context())) as conn:
            conn.request('GET', '/models')
            return conn.getresponse().status
    except (OSError, HTTPException):
        return None


class ReviewProbe:
    """Probe mode never opens the credential store and cannot install a key."""
    key = None
    remaining = 0

    def __init__(self, volume):
        self.volume = volume

    def diagnostics(self):
        import sys
        import shutil
        info = dict(python=sys.version.split()[0], crypto=None, aes_gcm=False,
                    volume_free_bytes=shutil.disk_usage(self.volume).free,
                    hosted_enabled=isinstance(self, HostedKey))
        try:
            import cryptography
            info['crypto'] = cryptography.__version__
            password = secrets.token_urlsafe(32)
            test = 'sk-' + secrets.token_urlsafe(32)
            info['aes_gcm'] = unseal(password, seal(password, test)) == test
        except Exception:
            pass
        info['models_http'] = model_endpoint_status()
        return info

    def configure(self, action, packet):
        raise ValueError('diagnostics only')


class HostedKey(ReviewProbe):
    def __init__(self, volume, password):
        super().__init__(volume)
        self.password = password
        self.key = None
        self.remaining = 0
        directory = Path(volume) / '.review-private'
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink() or directory.resolve() != directory:
            raise ValueError('invalid credential directory')
        directory.chmod(0o700)
        self.file = directory / 'credential.sqlite'
        if self.file.is_symlink():
            raise ValueError('invalid credential file')
        self.file.touch(mode=0o600, exist_ok=True)
        self.file.chmod(0o600)
        with closing(self.connect()) as db:
            db.execute('CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY CHECK(id=1), packet TEXT, remaining INTEGER)')
            row = db.execute('SELECT packet, remaining FROM config').fetchone()
        if row:
            try:
                self.key = unseal(password, row[0])
                self.remaining = row[1]
            except (ValueError, ImportError):
                print('Hosted AI unavailable; provision again or check dependency.', flush=True)

    def connect(self):
        return sqlite3.connect(self.file.as_uri() + '?mode=rw', uri=True)

    def configure(self, action, packet):
        if action == 'status':
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            return
        if action not in ('remove', 'install'):
            raise ValueError()
        key = unseal(self.password, packet) if action == 'install' else None
        with closing(self.connect()) as db, db:
            db.execute('PRAGMA secure_delete=ON')
            db.execute('DELETE FROM config')
            if key:
                db.execute('INSERT INTO config VALUES(1,?,?)', (packet, LIMIT))
        self.key = key
        self.remaining = LIMIT if key else 0

    def take(self):
        if not self.key or not self.remaining:
            raise ValueError()
        with closing(self.connect()) as db, db:
            if db.execute('UPDATE config SET remaining=remaining-1 WHERE remaining>0').rowcount != 1:
                raise ValueError()
        self.remaining -= 1
        return self.key
