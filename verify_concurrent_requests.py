"""Check that an idle socket and a slow map proxy do not block local pages."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import socket
from threading import Event, Thread
from unittest.mock import patch

from demo_web import DemoHandler, LocalDemoServer
from linjing_db import connect


def main():
    with closing(connect(':memory:', check_same_thread=False)) as db, LocalDemoServer(('127.0.0.1', 0), DemoHandler) as server:
        server.db = db
        server.pilot = False
        server.public_hosts = set()
        server.public_mode = False
        server.trust_proxy = False
        server.map_config = object()
        entered = Event()
        release = Event()

        def delayed_map(path, config):
            entered.set()
            if not release.wait(8):
                raise TimeoutError('Test did not release the map response')
            return b'map', 'text/plain'

        def request(path, method='GET'):
            with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=4)) as client:
                origin = f'http://127.0.0.1:{server.server_port}'
                client.request(method, path, headers={'Referer': origin + '/'})
                with client.getresponse() as response:
                    return response.status, response.read()

        loop = Thread(target=server.serve_forever)
        loop.start()
        try:
            with patch('demo_web.proxy_response', delayed_map), closing(
                    socket.create_connection(server.server_address, timeout=3)), ThreadPoolExecutor(9) as clients:
                map_response = clients.submit(request, '/_AMapService/')
                try:
                    assert entered.wait(3)
                    assert request('/healthz', 'HEAD') == (200, b'')
                    health_requests = [clients.submit(request, '/healthz') for _ in range(16)]
                    assert all(item.result(timeout=4) == (200, b'ok\n') for item in health_requests)
                finally:
                    release.set()
                assert map_response.result(timeout=4) == (200, b'map')
        finally:
            server.shutdown()
            loop.join(timeout=5)
    print('16 concurrent checks and HEAD completed during idle connection and delayed map response.')


if __name__ == '__main__':
    main()
