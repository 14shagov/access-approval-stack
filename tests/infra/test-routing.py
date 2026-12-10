#!/usr/bin/env python3
"""Config-only тесты Compose/Bash. С --caddy: adapt --validate без сети и томов.

Запуск из Bash: python3 tests/infra/test-routing.py [--caddy]
Для --caddy закреплённый образ Caddy уже должен быть доступен локально.
"""

from argparse import ArgumentParser
import json
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[2]
ACME_CA = 'https://acme-v02.api.letsencrypt.org/directory'
ACME_STAGING_CA = 'https://acme-staging-v02.api.letsencrypt.org/directory'
ROUTING_KEYS = {
    'STACK_MODE', 'TLS_MODE', 'ERP_HOST', 'AP_HOST', 'ERP_PORT', 'AP_PORT',
    'LOCAL_HTTP_PORT', 'LOCAL_HTTPS_PORT', 'LOCAL_AP_HTTPS_PORT',
    'PROXY_BIND_ADDRESS', 'PROXY_HTTP_PORT', 'PROXY_TRUSTED_CIDR',
    'ACME_CA', 'ACME_EMAIL', 'AP_FRONTEND_URL', 'ERPNEXT_SITE_NAME',
}
ENV = {key: val for key, val in os.environ.items()
       if key not in ROUTING_KEYS and not key.startswith((
           'COMPOSE_', 'RFA_DEFAULT_', 'RFA_DIRECT_', 'AP_', 'DB_', 'REDIS_'))}
VM = dict(STACK_MODE='vm', ERP_HOST='erp.example.test', AP_HOST='pieces.example.test')
SHARED = dict(STACK_MODE='vm', ERP_HOST='erp.example.test', AP_HOST='erp.example.test')
PEER = dict(PROXY_TRUSTED_CIDR='192.0.2.5/32')
ACME = dict(TLS_MODE='acme', ACME_EMAIL='ops@example.test')
PROXY = dict(TLS_MODE='proxy')
LOGGING = {'driver': 'json-file', 'options': {'max-size': '10m', 'max-file': '3'}}


def run(command, settings=None, expected_error=None):
    result = subprocess.run(command, cwd=ROOT, env=ENV | (settings or {}),
                            capture_output=True, text=True, encoding='utf-8', check=False)
    if expected_error:
        assert result.returncode and expected_error in result.stderr, result.stderr
    else:
        assert result.returncode == 0, result.stderr
    return result.stdout


def compose(settings, expected_error=None):
    out = run(['docker', 'compose', '--env-file', '.env.example', '-p', 'rfa-routing-config',
               'config', '--format', 'json'], settings, expected_error)
    if not expected_error:
        return json.loads(out)['services']


def resolve(settings, fixture='.env.example', expected_error=None):
    # Windows CreateProcess ищет раньше PATH в System32 (где свой WSL bash.exe).
    bash = shutil.which('bash')
    assert bash, 'Запустите проверку из Bash, на Windows — из Git Bash.'
    return run([bash, '-euc', 'source scripts/stack-config.sh; rfa_resolve_endpoints "$1"; '
                'printf "%s\\n" "$RFA_TLS" "$ERP_ORIGIN" "$AP_ORIGIN" "$EDGE_HTTP_PORT" '
                '"$RFA_EDGE_BIND_ADDRESS" "$RFA_ERP_SITE" "$RFA_PROXY_TRUSTED_CIDR"',
                'bash', fixture], settings, expected_error).splitlines()


def caddy_adapt(caddy, tls, listeners, erp_origin, ap_origin):
    command = ['docker', 'run', '--rm', '--pull=never', '--network=none',
               '--tmpfs', '/data', '--tmpfs', '/config', '--tmpfs', '/var/log/caddy']
    for mount in caddy['volumes']:
        if mount['type'] == 'bind':
            path = Path(mount['source']).resolve()
            assert path.is_relative_to(ROOT) and mount['read_only'], mount
            command += ['--mount', f'type=bind,source={path},target={mount["target"]},readonly']
    for key, value in caddy['environment'].items():
        command += ['-e', f'{key}={value}']
    out = run(command + [caddy['image'], 'caddy', 'adapt', '--adapter', 'caddyfile',
                         '--config', '/etc/caddy/Caddyfile', '--validate'])
    apps = json.loads(out)['apps']
    servers = apps['http']['servers'].values()
    assert {listener for server in servers for listener in server['listen']} == listeners
    issuers = [issuer for policy in apps.get('tls', {}).get('automation', {}).get('policies', [])
               for issuer in policy.get('issuers', [])]
    if tls == 'proxy':
        assert not issuers and all(server['automatic_https']['disable'] for server in servers)
    elif tls == 'internal':
        assert issuers and {issuer['module'] for issuer in issuers} == {'internal'}
    else:
        assert issuers and {(issuer['module'], issuer['ca']) for issuer in issuers} == {
            ('acme', caddy['environment']['ACME_CA'])}
    if tls != 'proxy':
        # Целевой host берётся из профиля, а не из произвольного заголовка запроса.
        assert f'{erp_origin}{{http.request.uri}}' in out, out
        assert f'{ap_origin}{{http.request.uri}}' in out, out


def check(title, settings, erp, ap, edge, bind, with_caddy, site='erp.local', ca=None):
    services = compose(settings)
    caddy = services['caddy']
    tls = settings.get('TLS_MODE') or 'internal'
    erp_host, erp_port = erp.split(':')
    ap_host, ap_port = ap.split(':')
    erp_origin, ap_origin = f'https://{erp}', f'https://{ap}'
    expected_ports = {(bind, edge, 80)}
    if tls != 'proxy':
        expected_ports |= {(bind, erp_port, int(erp_port)), (bind, ap_port, int(ap_port))}
    published = [(name, port.get('host_ip', ''), str(port['published']), port['target'], port['protocol'])
                 for name, service in services.items() for port in service.get('ports', ())]
    assert sorted(published) == sorted(('caddy', *port, 'tcp') for port in expected_ports), published
    assert len(services) == 15 and all(service.get('logging') == LOGGING for service in services.values())
    assert caddy['environment']['ERP_HOST'] == erp_host and caddy['environment']['ERP_PORT'] == erp_port
    assert caddy['environment']['AP_HOST'] == ap_host and caddy['environment']['AP_PORT'] == ap_port
    assert caddy['environment'].get('ACME_CA') == ca
    assert caddy['environment'].get('ACME_EMAIL') == settings.get('ACME_EMAIL')
    assert caddy['environment'].get('PROXY_TRUSTED_CIDR') == settings.get('PROXY_TRUSTED_CIDR')
    assert services['frontend']['environment']['FRAPPE_SITE_NAME_HEADER'] == site
    assert services['app']['environment']['AP_FRONTEND_URL'] == ap_origin
    assert services['worker']['environment']['AP_FRONTEND_URL'] == 'http://app'
    assert resolve(settings) == [tls, erp_origin, ap_origin, edge, bind, site,
                                 settings.get('PROXY_TRUSTED_CIDR', '')]
    if with_caddy:
        caddy_adapt(caddy, tls, {f':{target}' for _, _, target in expected_ports}, erp_origin, ap_origin)
    print(f'PASS {title}', flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--caddy', action='store_true', help='проверить Caddy в изолированном контейнере')
    caddy = parser.parse_args().caddy
    check('local/internal, порты по умолчанию', {'TLS_MODE': ''}, 'localhost:9443', 'localhost:9444',
          '9080', '127.0.0.1', caddy)
    check('local/internal, browser-порты и независимое имя сайта',
          dict(LOCAL_HTTP_PORT='29080', LOCAL_HTTPS_PORT='29443', LOCAL_AP_HTTPS_PORT='29444',
               AP_FRONTEND_URL='https://ignored.example.test', ERPNEXT_SITE_NAME='stored-site.local'),
          'localhost:29443', 'localhost:29444', '29080', '127.0.0.1', caddy, site='stored-site.local')
    check('local/acme, два имени и staging CA (только конфигурация)',
          ACME | dict(ERP_HOST='erp.example.test', AP_HOST='pieces.example.test', ERP_PORT='443',
                      AP_PORT='443', ACME_CA=ACME_STAGING_CA),
          'erp.example.test:443', 'pieces.example.test:443', '80', '127.0.0.1', caddy, ca=ACME_STAGING_CA)
    check('vm/internal, два имени на 443', VM, 'erp.example.test:443', 'pieces.example.test:443', '80', '', caddy)
    check('vm/internal, одно имя на двух портах', SHARED | dict(AP_PORT='8443'),
          'erp.example.test:443', 'erp.example.test:8443', '80', '', caddy)
    check('vm/acme, production CA', VM | ACME,
          'erp.example.test:443', 'pieces.example.test:443', '80', '', caddy, ca=ACME_CA)
    check('vm/acme, staging CA и одно имя на двух портах', SHARED | ACME | dict(AP_PORT='8443', ACME_CA=ACME_STAGING_CA),
          'erp.example.test:443', 'erp.example.test:8443', '80', '', caddy, ca=ACME_STAGING_CA)
    check('vm/proxy, два имени на 443; IPv6 peer', VM | PROXY | dict(PROXY_TRUSTED_CIDR='2001:db8::5/128'),
          'erp.example.test:443', 'pieces.example.test:443', '80', '127.0.0.1', caddy)
    check('vm/proxy, два внешних порта и один HTTP bind', SHARED | PROXY | PEER | dict(
          ERP_PORT='8443', AP_PORT='9443', PROXY_HTTP_PORT='18080', PROXY_BIND_ADDRESS='192.0.2.6'),
          'erp.example.test:8443', 'erp.example.test:9443', '18080', '192.0.2.6', caddy)
    check('local/proxy, используется прежний порт HTTP', PROXY | PEER | dict(LOCAL_HTTP_PORT='29080'),
          'localhost:9443', 'localhost:9444', '29080', '127.0.0.1', caddy)
    compose(VM | ACME | dict(ACME_EMAIL=''), 'ACME_EMAIL')
    compose(VM | PROXY, 'PROXY_TRUSTED_CIDR')
    compose(VM | dict(ERP_HOST=''), 'ERP_HOST')
    resolve(SHARED, expected_error='ERPNext')
    resolve(VM | ACME | dict(ERP_PORT='8443', AP_PORT='9443'), expected_error='443')
    print('PASS обязательные настройки и проверки адресов')

    outputs = resolve({'ERP_HOST': 'shell.example.test', 'PROXY_HTTP_PORT': ''},
                      'tests/infra/test-routing.defaults')
    assert outputs == ['proxy', 'https://shell.example.test:443', 'https://pieces.example.test:8443',
                       '80', '127.0.0.1', 'stored-site.local', '192.0.2.5/32']
    print('PASS shell-first, литералы dotenv (без выполнения) и ротация 10m × 3 у всех 15 сервисов')


if __name__ == '__main__':
    main()
