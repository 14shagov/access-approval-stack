#!/usr/bin/env python3
"""HTTPS-шлюз → Caddy proxy → имитации ERP/AP. Запуск отдельный от основного Compose.

python3 tests/infra/test-routing.live.py — нужен локальный образ caddy:2.11.9-alpine.
"""

from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import ssl
import subprocess
from time import monotonic, sleep
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]
IMAGE = 'caddy:2.11.9-alpine'
HOST = 'stack.example.test'
LABEL = 'dev.rfa.routing-live'


def docker(*args, check=True):
    return subprocess.run(['docker', *args], cwd=ROOT, capture_output=True, text=True,
                          encoding='utf-8', timeout=45, check=check)


def output(*args):
    return docker(*args).stdout.strip()


def start(project, role, aliases, mounts, extra=()):
    args = ['run', '-d', '--pull=never', '--name', f'{project}-{role}',
            '--label', f'{LABEL}={project}', '--network', project,
            '--tmpfs', '/data', '--tmpfs', '/config', '--tmpfs', '/var/log/caddy']
    for alias in aliases:
        args += ['--network-alias', alias]
    for source, target in mounts:
        args += ['--mount', f'type=bind,source={ROOT / source},target=/etc/caddy/{target},readonly']
    return output(*args, *extra, IMAGE)


def endpoint(gateway):
    bind = output('port', gateway, '443/tcp')
    host, port = bind.split(':')
    assert host == '127.0.0.1' and int(port) > 1024, bind
    deadline = monotonic() + 25
    while monotonic() < deadline:
        probe = docker('exec', gateway, 'wget', '-qO-', '-T', '2',
                       'http://127.0.0.1:2019/pki/ca/local', check=False)
        if not probe.returncode:
            ca = json.loads(probe.stdout)['root_certificate']
            return int(port), ssl.create_default_context(cadata=ca)
        sleep(0.25)
    raise AssertionError('HTTPS-шлюз не запустил свой локальный CA')


def request(port, context, authority, path='/'):
    # Соединяемся с loopback, сохраняя проверку имени TLS (SNI) и внешний Host.
    with socket.create_connection(('127.0.0.1', port), timeout=5) as raw:
        with context.wrap_socket(raw, server_hostname=HOST) as stream:
            conn = HTTPConnection('127.0.0.1')
            conn.sock = stream
            conn.request('GET', path, headers={'Host': authority})
            response = conn.getresponse()
            return response.status, response.read().decode('utf-8')


def containers(project):
    ids = output('container', 'ls', '-aq', '--filter', f'label={LABEL}={project}').splitlines()
    return json.loads(output('container', 'inspect', *ids)) if ids else []


def cleanup(project):
    owned = containers(project)
    for info in owned:
        assert info['Name'].startswith(f'/{project}-') and info['Config']['Labels'][LABEL] == project
        output('container', 'rm', '-f', info['Id'])
    networks = output('network', 'ls', '-q', '--filter', f'label={LABEL}={project}').splitlines()
    for network in networks:
        info, = json.loads(output('network', 'inspect', network))
        assert info['Name'] == project and info['Labels'][LABEL] == project
        output('network', 'rm', info['Id'])
    assert not containers(project)
    assert not output('network', 'ls', '-q', '--filter', f'label={LABEL}={project}')
    print(f'CLEANUP: {len(owned)} контейнера, {len(networks)} сеть; остатков нет.', flush=True)


def main():
    project = 'rfa-routing-live-' + uuid4().hex[:12]
    tests = 'tests/infra/test-routing.'
    try:
        # Internal bridge подавляет даже loopback publish. Убираем исходящий NAT,
        # оставляя входящую публикацию 127.0.0.1 для HTTPS клиента.
        output('network', 'create', '--opt', 'com.docker.network.bridge.enable_ip_masquerade=false',
               '--label', f'{LABEL}={project}', project)
        gateway = start(project, 'gateway', [], [(tests + 'gateway.caddy', 'Caddyfile')],
                        ('-p', '127.0.0.1::443/tcp'))
        mock = start(project, 'mock', ['frontend', 'app'], [(tests + 'mock.caddy', 'Caddyfile')])
        gateway_info, = json.loads(output('container', 'inspect', gateway))
        peer = gateway_info['NetworkSettings']['Networks'][project]['IPAddress']
        assert peer
        start(project, 'edge', ['edge'], [('caddy/Caddyfile.proxy', 'Caddyfile'),
                                        ('caddy/common.caddy', 'common.caddy')],
              ('-e', f'PROXY_TRUSTED_CIDR={peer}/32', '-e', f'ERP_HOST={HOST}', '-e', 'ERP_PORT=443',
               '-e', f'AP_HOST={HOST}', '-e', 'AP_PORT=9443'))
        owned = containers(project)
        assert len(owned) == 3 and all(m['Type'] != 'volume' for c in owned for m in c['Mounts'])
        port, context = endpoint(gateway)

        for target, authority in [('erp', HOST), ('erp', HOST + ':443'), ('ap', HOST + ':9443')]:
            expected = (200, f'{target}|{authority}|{authority}|https')
            received = request(port, context, authority)
            assert received == expected, received
        print('PASS TLS и split ports: ERP/AP получают точные Host, X-Forwarded-Host, https', flush=True)
        for path in ('/bad-proto', '/duplicate-proto'):
            status, _ = request(port, context, HOST, path)
            assert status == 403, (path, status)
        for authority in ('unknown.example.test', HOST + ':8443'):
            status, _ = request(port, context, authority)
            assert status == 421, (authority, status)
        untrusted = docker('exec', mock, 'wget', '-S', '-O', '/dev/null', '-T', '4',
                           '--header', 'X-Forwarded-Proto: https',
                           '--header', f'X-Forwarded-For: {peer}',
                           '--header', f'Host: {HOST}:9443', 'http://edge/', check=False)
        assert untrusted.returncode and '403 Forbidden' in untrusted.stderr, untrusted.stderr
        print('PASS 403 для неверного/двойного proto и чужого peer; 421 для чужого Host/порта', flush=True)
    except Exception as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            print(exc.stderr, flush=True)
        for info in containers(project):
            print(info['Name'], docker('logs', '--tail', '15', info['Id'], check=False).stderr, flush=True)
        raise
    finally:
        cleanup(project)


if __name__ == '__main__':
    main()
