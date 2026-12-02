"""Routing/authentication regressions for the optional LAN relay."""
import importlib.util
from pathlib import Path
import unittest
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

spec = importlib.util.spec_from_file_location(
    'relay', Path(__file__).resolve().parents[2] / 'scripts/zed_lan_relay.py')
relay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(relay)
AUTHORITY = '192.168.1.2:8766'


class RelayTests(unittest.TestCase):
    def translate(self, request):
        return relay.translated_request(request, AUTHORITY, 8765)

    def test_preserves_authentication_controller_and_body(self):
        request = (b'POST /api/v1/lease/takeover HTTP/1.1\r\nHost: 192.168.1.2:8766\r\n'
                   b'Origin: http://192.168.1.2:8766\r\nX-ZED-Token: secret\r\n'
                   b'X-ZED-Controller: identity\r\nContent-Length: 4\r\n\r\ntest')
        result = self.translate(request)
        self.assertIn(b'Host: 127.0.0.1:8765\r\n', result)
        self.assertIn(b'Origin: http://127.0.0.1:8765\r\n', result)
        self.assertIn(b'X-ZED-Token: secret\r\nX-ZED-Controller: identity', result)
        self.assertTrue(result.endswith(b'\r\n\r\ntest'))

    def test_websocket_handshake_and_buffered_bytes_survive(self):
        request = (b'GET /api/v1/stream/rgb?v=1&token=secret HTTP/1.1\r\n'
                   b'Host: 192.168.1.2:8766\r\nUpgrade: websocket\r\n'
                   b'Connection: Upgrade\r\nSec-WebSocket-Key: example\r\n\r\n\x82\x00')
        self.assertTrue(self.translate(request).endswith(b'\r\n\r\n\x82\x00'))
        self.assertIn(b'Upgrade: websocket', self.translate(request))

    def test_invalid_origins_hosts_and_framing_are_rejected(self):
        cases = [b'Host: evil.example', b'Host: 192.168.1.2:8766\r\nOrigin: https://evil.example',
                 b'Host: 192.168.1.2:8766\r\nOrigin: null',
                 b'Host: 192.168.1.2:8766\r\nHost: evil.example',
                 b'Host: 192.168.1.2:8766\r\nTransfer-Encoding: chunked',
                 b'Host: 192.168.1.2:8766\r\nContent-Length: 5000']
        for headers in cases:
            with self.subTest(headers=headers), self.assertRaises(ValueError):
                self.translate(b'GET / HTTP/1.1\r\n' + headers + b'\r\n\r\n')

    def test_missing_credentials_are_not_filled_in(self):
        result = self.translate(b'GET /api/v1/status HTTP/1.1\r\nHost: 192.168.1.2:8766\r\n\r\n')
        self.assertNotIn(b'X-ZED-Token', result)

    def test_tailscale_hostname_and_ip_are_valid_but_must_match_origin(self):
        authorities = {'100.75.185.124:8766', 'thinkpad.example.ts.net:8766'}
        for host in authorities:
            request = (f'GET /api/v1/status HTTP/1.1\r\nOrigin: http://{host}\r\n'
                       f'Host: {host}\r\n\r\n').encode()
            self.assertIn(b'Origin: http://127.0.0.1:8765',
                          relay.translated_request(request, authorities, 8765))
        mismatched = (b'GET / HTTP/1.1\r\nHost: 100.75.185.124:8766\r\n'
                      b'Origin: http://thinkpad.example.ts.net:8766\r\n\r\n')
        with self.assertRaises(ValueError):
            relay.translated_request(mismatched, authorities, 8765)


class ProbeTests(unittest.TestCase):
    def setUp(self):
        class Handler(BaseHTTPRequestHandler):
            server_version = 'zed-web-gateway/1'
            sys_version = ''

            def do_GET(self):
                token = self.headers.get('X-ZED-Token')
                self.server.tokens.append(token)
                authorized = token == 'expected'
                self.send_response(200 if authorized or not self.server.gateway else 401)
                self.end_headers()
                self.wfile.write(b'STATE=VIEWING\nUNIT=active\n' if authorized else b'Unauthorized\n')

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.tokens = []
        self.server.gateway = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_existing_authenticated_gateway_is_reusable(self):
        self.assertEqual(relay.probe_share('127.0.0.1', self.server.server_port, 'expected'), 0)
        self.assertEqual(self.server.tokens, [None, 'expected'])

    def test_wrong_gateway_token_is_not_reusable(self):
        self.assertEqual(relay.probe_share('127.0.0.1', self.server.server_port, 'different'), 2)

    def test_unrelated_http_service_does_not_receive_token(self):
        self.server.gateway = False
        self.assertEqual(relay.probe_share('127.0.0.1', self.server.server_port, 'expected'), 2)
        self.assertEqual(self.server.tokens, [None])

    def test_absent_listener_can_be_started(self):
        with socket.socket() as available:
            available.bind(('127.0.0.1', 0))
            port = available.getsockname()[1]
        self.assertEqual(relay.probe_share('127.0.0.1', port, 'expected'), 1)


if __name__ == '__main__':
    unittest.main()
