"""Offline checks for both public notice download transports."""
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import collect_longcheng as source


def check():
    return source.fetch_public_document('https://example.invalid/private', 100)


for platform in ('nt', 'posix'):
    with patch.object(source, 'os', SimpleNamespace(name=platform, environ={})), \
            patch.object(source.subprocess, 'run') as curl, patch.object(source, 'urlopen') as get:
        curl.return_value = SimpleNamespace(stdout=b'123200', returncode=0)
        get.return_value.__enter__.return_value.read.return_value = b'123'
        assert check() == b'123'
        for status in (401, 403, 404, 410, 429, 502, 503):
            curl.return_value = SimpleNamespace(stdout=str(status).encode(), returncode=22)
            get.side_effect = HTTPError('private', status, 'private', {}, BytesIO(b'private'))
            try:
                check()
            except ValueError as error:
                assert 'HTTP {}'.format(status) in str(error) and 'private' not in str(error)
            else:
                raise AssertionError(status)
        if platform == 'posix':
            for reason, hint in [(source.ssl.SSLError(), 'TLS'), (source.socket.gaierror(), 'DNS'),
                                 (TimeoutError(), '超时')]:
                get.side_effect = source.URLError(reason)
                try:
                    check()
                except ValueError as error:
                    assert hint in str(error)
                else:
                    raise AssertionError(hint)
print('PASS notice HTTP status and redaction, curl and urllib')
