#!/usr/bin/env python3
"""Share a loopback ZED SSH tunnel on one explicit LAN IPv4 address.

Passes HTTP and WebSockets without decoding/re-encoding. Gateway bearer tokens
are still required. Only this listener's exact browser Origin is translated to
loopback; unrelated origins and Host headers are rejected.
"""
import argparse
import errno
import ipaddress
import re
import selectors
import socket
import socketserver
import sys
import urllib.error
import urllib.request

MAX_HEADERS = 32768


def translated_request(data, authority, upstream_port):
    authorities = {authority} if isinstance(authority, str) else set(authority)
    head, body = data.split(b'\r\n\r\n', 1)
    lines = head.decode('iso-8859-1').split('\r\n')
    method, target, version = lines[0].split(' ')
    if method not in ('GET', 'HEAD', 'POST') or not target.startswith('/') or target.startswith('//'):
        raise ValueError('Unsupported request')
    if version != 'HTTP/1.1':
        raise ValueError('HTTP/1.1 required')
    headers = []
    seen = set()
    request_host = None
    request_origin = None
    for line in lines[1:]:
        name, value = line.split(':', 1)
        name, value = name.lower(), value.strip()
        if name in ('host', 'origin', 'content-length', 'transfer-encoding'):
            if name in seen:
                raise ValueError('Duplicate routing/framing header')
            seen.add(name)
        if name == 'host':
            if value not in authorities:
                raise ValueError('Unexpected Host')
            request_host = value
            line = f'Host: 127.0.0.1:{upstream_port}'
        elif name == 'origin':
            request_origin = value
            line = f'Origin: http://127.0.0.1:{upstream_port}'
        elif name == 'transfer-encoding':
            raise ValueError('Chunked requests are not supported')
        elif name == 'content-length':
            if not value.isdigit() or int(value) > 4096:
                raise ValueError('Control request too large')
        headers.append(line)
    if 'host' not in seen:
        raise ValueError('Host required')
    if request_origin is not None and request_origin != f'http://{request_host}':
        raise ValueError('Cross-origin access denied')
    return ('\r\n'.join([lines[0], *headers]) + '\r\n\r\n').encode('iso-8859-1') + body


class Relay(socketserver.BaseRequestHandler):
    def reply(self, status, message):
        body = (message + '\n').encode()
        self.request.sendall((f'HTTP/1.1 {status}\r\nConnection: close\r\n'
                              f'Content-Type: text/plain\r\nContent-Length: {len(body)}\r\n\r\n').encode() + body)

    def handle(self):
        self.request.settimeout(10)
        try:
            data = b''
            while b'\r\n\r\n' not in data:
                chunk = self.request.recv(8192)
                if not chunk:
                    return
                data += chunk
                if len(data.split(b'\r\n\r\n', 1)[0]) > MAX_HEADERS:
                    raise ValueError('Headers too large')
            request = translated_request(data, self.server.authority, self.server.upstream_port)
        except (ValueError, UnicodeError):
            self.reply('403 Forbidden', 'Invalid host, origin, or request')
            return
        except OSError:
            return
        try:
            upstream = socket.create_connection(('127.0.0.1', self.server.upstream_port), timeout=5)
        except OSError:
            self.reply('502 Bad Gateway', 'ZED tunnel unavailable; restart zed_web_console.sh on the sharing computer')
            return
        try:
            with upstream, selectors.DefaultSelector() as selector:
                upstream.sendall(request)
                self.request.settimeout(10)
                upstream.settimeout(10)
                selector.register(self.request, selectors.EVENT_READ, upstream)
                selector.register(upstream, selectors.EVENT_READ, self.request)
                while True:
                    for key, _ in selector.select(timeout=30):
                        chunk = key.fileobj.recv(65536)
                        if not chunk:
                            return
                        key.data.sendall(chunk)
        except OSError:
            return


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def probe_share(host, port, token, mode='live'):
    """0: same authenticated gateway; 1: no listener; 2: other/unhealthy listener.

    Check the unauthenticated gateway identity before sending a token to an
    occupied port. This also works with an already-running older relay.
    """
    origin = f'http://{host}:{port}'
    url = f'{origin}/api/v1/status?mode={mode}'
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(url, headers={'Origin': origin}), timeout=2):
            return 2
    except urllib.error.HTTPError as error:
        if error.code != 401 or error.headers.get('Server', '').strip() != 'zed-web-gateway/1':
            return 2
    except urllib.error.URLError as error:
        return 1 if getattr(error.reason, 'errno', None) == errno.ECONNREFUSED else 2
    except OSError:
        return 2
    try:
        request = urllib.request.Request(url, headers={'Origin': origin, 'X-ZED-Token': token})
        with opener.open(request, timeout=3) as response:
            body = response.read(65536).decode('utf-8')
            if response.headers.get('Server', '').strip() == 'zed-web-gateway/1' and \
                    any(line.startswith('STATE=') for line in body.splitlines()):
                return 0
    except (OSError, ValueError):
        pass
    return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True, help='Explicit LAN IPv4 address, not 0.0.0.0')
    parser.add_argument('--hostname', default='', help='Optional exact Tailscale DNS name for this listener')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--upstream-port', type=int, default=8765)
    parser.add_argument('--probe', action='store_true', help='Check an existing relay; token comes from stdin')
    parser.add_argument('--mode', choices=('live', 'replay'), default='live')
    args = parser.parse_args()
    address = ipaddress.IPv4Address(args.host)
    if address.is_unspecified or address.is_loopback or address.is_multicast:
        parser.error('--host must be this computer\'s LAN IPv4 address')
    if not all(1 <= port <= 65535 for port in (args.port, args.upstream_port)):
        parser.error('Ports must be between 1 and 65535')
    if args.hostname and not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,251}[a-z0-9]', args.hostname):
        parser.error('Invalid sharing hostname')
    if args.probe:
        raise SystemExit(probe_share(args.host, args.port, sys.stdin.read().strip(), args.mode))
    try:
        server = Server((args.host, args.port), Relay)
    except OSError as error:
        raise SystemExit(f'Cannot share ZED at {args.host}:{args.port}: {error.strerror}')
    with server:
        server.authority = {f'{args.host}:{args.port}'}
        if args.hostname:
            server.authority.add(f'{args.hostname}:{args.port}')
        server.upstream_port = args.upstream_port
        print(f'ZED sharing relay: http://{args.host}:{args.port}/ (gateway token required)', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
