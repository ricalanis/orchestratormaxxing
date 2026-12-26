"""Browser session authentication with production enforcement enabled."""
import asyncio
import hashlib
import hmac
import secrets
import subprocess
import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from starlette.responses import Response
from starlette.testclient import TestClient

from dashboard import api

TOKEN = 'session-auth-fixture-only'
TAILNET_USER = 'operator@example.test'


def login_code(token=TOKEN, expires=None, nonce=None):
    payload = f'{int(time.time()) + 600 if expires is None else expires}.{nonce or secrets.token_hex(16)}'
    key = hmac.new(token.encode(), b'hermes-login-v1', hashlib.sha256).digest()
    signature = hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()
    return f'{payload}.{signature}'


@pytest.fixture(autouse=True)
def real_auth(monkeypatch):
    monkeypatch.delenv('TESTING', raising=False)
    monkeypatch.setattr(api, '_DASH_TOKEN', TOKEN)
    monkeypatch.setattr(api, '_used_login_nonces', {})


@pytest.fixture
def client():
    with TestClient(api.app, base_url='https://hermes.test', follow_redirects=False) as value:
        yield value


def test_correct_login_cookie_and_constant_time_compare(client):
    with patch.object(api.hmac, 'compare_digest', wraps=hmac.compare_digest) as compare:
        response = client.post('/login', data={'token': TOKEN})
    assert response.status_code == 303
    assert response.headers['location'] == '/'
    compare.assert_any_call(TOKEN.encode(), TOKEN.encode())
    cookie = response.headers['set-cookie']
    for flag in ['HttpOnly', 'Secure', 'SameSite=strict', 'Path=/', 'Max-Age=2592000']:
        assert flag in cookie
    assert TOKEN not in cookie
    assert response.cookies[api._SESSION_COOKIE] == api._dashboard_session_value()


@pytest.mark.parametrize('supplied', ['wrong', '', 'invalid-\u2603'])
def test_wrong_login_has_no_cookie_or_secret_echo(client, supplied):
    response = client.post('/login', data={'token': supplied})
    assert response.status_code == 401
    assert 'set-cookie' not in response.headers
    assert TOKEN not in response.text
    assert 'value=' not in response.text


def test_login_page_and_both_dashboards_have_no_token(client):
    for path in ['/login', '/', '/sprint-editor', '/?tab=today']:
        response = client.get(path)
        assert response.status_code == 200
        assert TOKEN not in response.text
        assert 'name="dashboard-token"' not in response.text
    assert 'DASHBOARD_TOKEN' not in api.templates.env.globals


async def gate_passed(scope, receive, send):
    await Response(status_code=204)(scope, receive, send)


@pytest.mark.parametrize('method,headers,cookie,expected', [
    ('POST', {}, False, 401),
    ('POST', {}, True, 401),
    ('POST', {'X-Hermes-CSRF': '0'}, True, 401),
    ('POST', {'X-Hermes-CSRF': '1'}, True, 204),
    ('PATCH', {'X-Hermes-CSRF': '1'}, True, 204),
    ('DELETE', {'X-Hermes-CSRF': '1'}, True, 204),
    ('PUT', {'X-Hermes-CSRF': '1'}, True, 204),
    ('POST', {'Authorization': f'Bearer {TOKEN}'}, False, 204),
    ('POST', {'Authorization': 'Bearer wrong'}, False, 401),
    ('GET', {}, False, 204),
])
def test_mutating_gate(method, headers, cookie, expected):
    client = TestClient(api.MutatingAuthMiddleware(gate_passed), base_url='https://hermes.test')
    if cookie:
        client.cookies.set(api._SESSION_COOKIE, api._dashboard_session_value())
    assert client.request(method, '/api/__security_probe', headers=headers).status_code == expected


@pytest.mark.parametrize('path', ['/api/personal/okrs', '/api/suggestions',
    '/api/suggestions/example', '/api/objectives', '/api/personal/cogload/weekly'])
def test_sensitive_get_accepts_session_without_csrf(path):
    client = TestClient(api.MutatingAuthMiddleware(gate_passed), base_url='https://hermes.test')
    assert client.get(path).status_code == 401
    client.cookies.set(api._SESSION_COOKIE, api._dashboard_session_value())
    assert client.get(path).status_code == 204


@pytest.mark.parametrize('method,headers,expected', [
    ('POST', {'Tailscale-User-Login': TAILNET_USER, 'X-Hermes-CSRF': '1'}, 401),
    ('PATCH', {'Tailscale-User-Login': ' Operator@Example.TEST ', 'X-Hermes-CSRF': '1'}, 401),
    ('POST', {'Tailscale-User-Login': TAILNET_USER}, 401),
    ('POST', {'Tailscale-User-Login': 'someone-else@example.test', 'X-Hermes-CSRF': '1'}, 401),
    ('POST', {'Tailscale-User-Login': '', 'X-Hermes-CSRF': '1'}, 401),
    ('POST', {'X-Hermes-CSRF': '1'}, 401),
    ('GET', {'Tailscale-User-Login': TAILNET_USER}, 401),
])
def test_tailnet_identity_gate(method, headers, expected):
    client = TestClient(api.MutatingAuthMiddleware(gate_passed), base_url='https://hermes.test')
    path = '/api/personal/okrs' if method == 'GET' else '/api/__security_probe'
    assert client.request(method, path, headers=headers).status_code == expected


def test_empty_tailnet_allowlist_admits_no_one(monkeypatch):
    client = TestClient(api.MutatingAuthMiddleware(gate_passed), base_url='https://hermes.test')
    assert client.post('/api/__security_probe', headers={
        'Tailscale-User-Login': '', 'X-Hermes-CSRF': '1'}).status_code == 401
    assert client.get('/api/personal/okrs', headers={
        'Tailscale-User-Login': TAILNET_USER}).status_code == 401


def test_invalid_session_is_rejected():
    client = TestClient(api.MutatingAuthMiddleware(gate_passed), base_url='https://hermes.test')
    client.cookies.set(api._SESSION_COOKIE, 'invalid')
    assert client.post('/api/__security_probe', headers={'X-Hermes-CSRF': '1'}).status_code == 401


def test_link_works_once(client):
    code = login_code()
    response = client.get('/login', params={'code': code})
    assert response.status_code == 303
    assert response.cookies[api._SESSION_COOKIE] == api._dashboard_session_value()
    assert code not in response.text
    response = client.get('/login', params={'code': code})
    assert response.status_code == 401
    assert 'set-cookie' not in response.headers
    assert code not in response.text


@pytest.mark.parametrize('kind', ['expired', 'tampered', 'too-far', 'malformed'])
def test_invalid_links(client, kind):
    if kind == 'expired':
        code = login_code(expires=int(time.time()) - 1)
    elif kind == 'too-far':
        code = login_code(expires=int(time.time()) + 601)
    elif kind == 'tampered':
        code = login_code()
        code = code[:-1] + ('0' if code[-1] != '0' else '1')
    else:
        code = '\u2603.invalid'
    response = client.get('/login', params={'code': code})
    assert response.status_code == 401
    assert 'set-cookie' not in response.headers


def test_rotation_invalidates_cookie_and_unused_link(client, monkeypatch):
    client.post('/login', data={'token': TOKEN})
    code = login_code()
    monkeypatch.setattr(api, '_DASH_TOKEN', 'rotated-fixture-token')
    assert client.post('/api/__security_probe', headers={'X-Hermes-CSRF': '1'}).status_code == 401
    assert client.get('/api/personal/okrs').status_code == 401
    assert client.get('/login', params={'code': code}).status_code == 401
    assert client.post('/api/__security_probe', headers={
        'Authorization': f'Bearer {TOKEN}'}).status_code == 401


def test_nonce_consumption_is_atomic_and_expiry_prunes():
    code = login_code()
    api._used_login_nonces['expired-fixture-nonce'] = int(time.time()) - 1
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(api._consume_login_code, [code] * 8))
    assert results.count(True) == 1
    assert 'expired-fixture-nonce' not in api._used_login_nonces


def test_login_query_redacted_from_outer_access_log_scope():
    scope = {'type': 'http', 'path': '/login', 'query_string': b'code=fixture'}
    seen = []

    async def downstream(inner, receive, send):
        seen.append(inner['query_string'])

    asyncio.run(api.LoginQueryRedactionMiddleware(downstream)(scope, None, None))
    assert seen == [b'code=fixture']
    assert scope['query_string'] == b''


def run_login_link(tmp_path, **env):
    token_path = tmp_path / '.config/orchestratormaxxing/dashboard-token'
    token_path.parent.mkdir(parents=True)
    token_path.write_text(TOKEN)
    token_path.with_name('fleet.env').write_text('ORCHESTRATORMAXXING_DASHBOARD_URL=https://fleet.example.test:5555/\n')
    script = Path(__file__).resolve().parents[1] / 'scripts/dashboard-login-link.py'
    return subprocess.run([sys.executable, str(script)], cwd=tmp_path, env={'HOME': str(tmp_path), **env},
                          text=True, capture_output=True, timeout=10)


@pytest.mark.parametrize('env,host', [
    ({}, 'fleet.example.test:5555'),
    ({'ORCHESTRATORMAXXING_DASHBOARD_URL': 'https://dashboard.example.test/'}, 'dashboard.example.test'),
    ({'DASHBOARD_URL': 'https://override.example.test'}, 'override.example.test'),
])
def test_link_script_generates_a_server_accepted_code(client, tmp_path, env, host):
    result = run_login_link(tmp_path, **env)
    assert result.returncode == 0, result.stderr
    link = result.stdout.strip()
    parsed = urlsplit(link)
    assert parsed.scheme == 'https'
    assert parsed.netloc == host
    assert parsed.path == '/login'
    assert TOKEN not in link
    code = parse_qs(parsed.query)['code'][0]
    assert client.get('/login', params={'code': code}).status_code == 303
    assert client.get('/login', params={'code': code}).status_code == 401


def test_link_script_uses_local_dashboard_without_a_fleet(tmp_path):
    result = run_login_link(tmp_path, ORCHESTRATORMAXXING_FLEET_ENV=str(tmp_path / 'absent.env'))
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith('http://127.0.0.1:3000/login?code=')


@pytest.mark.parametrize('url', ['http://remote.example.test', 'https://user@example.test',
                                 'https://example.test/?redirect=', 'https://example.test#fragment',
                                 'https://example.test:bad', 'https://example.test\nbad'])
def test_link_script_rejects_unsafe_base_without_printing_code(tmp_path, url):
    result = run_login_link(tmp_path, DASHBOARD_URL=url)
    assert result.returncode != 0
    assert 'DASHBOARD_URL' in result.stderr
    assert not result.stdout


@pytest.fixture
def renewal_outline(monkeypatch):
    from dashboard.outline import router

    def read(can_write=True, *, include_starred=False, calendar=False):
        return {'can_write': can_write}, []

    monkeypatch.setattr(router.bridge, 'read', read)
    monkeypatch.setattr(router.bridge, 'details', lambda task_id: {'id': task_id})
    monkeypatch.setattr(router.bridge, 'mutate', lambda *args, **kwargs: Response(status_code=200))


def assert_renewal_cookie(response, login):
    from http.cookies import SimpleCookie

    headers = response.headers.get_list('set-cookie')
    assert len(headers) == 1
    renewed = SimpleCookie(headers[0])
    signed_in = SimpleCookie(login.headers['set-cookie'])
    assert list(renewed) == [api._SESSION_COOKIE]
    cookie = renewed[api._SESSION_COOKIE]
    original = signed_in[api._SESSION_COOKIE]
    assert cookie.value == original.value == api._dashboard_session_value()
    assert dict(cookie) == dict(original)
    assert cookie['max-age'] == '2592000'
    assert cookie['httponly'] and cookie['secure']
    assert cookie['samesite'] == 'strict'
    assert cookie['path'] == '/'


@pytest.mark.parametrize('conditional', [False, True])
def test_outline_renewal_valid_session(client, renewal_outline, conditional):
    login = client.post('/login', data={'token': TOKEN})
    first = client.get('/api/v1/outline')
    assert first.status_code == 200
    assert first.json()['can_write'] is True
    headers = {'If-None-Match': first.headers['etag']} if conditional else {}
    response = client.get('/api/v1/outline', headers=headers)
    assert response.status_code == (304 if conditional else 200)
    assert_renewal_cookie(response, login)


@pytest.mark.parametrize('credential,can_write', [
    ('none', False), ('wrong', False), ('empty', False), ('bearer', True), ('tailnet', False),
])
@pytest.mark.parametrize('conditional', [False, True])
def test_outline_renewal_requires_cookie(client, renewal_outline, credential, can_write, conditional):
    headers = {}
    if credential in ('wrong', 'empty'):
        client.cookies.set(api._SESSION_COOKIE, 'wrong' if credential == 'wrong' else '')
    elif credential == 'bearer':
        headers['Authorization'] = f'Bearer {TOKEN}'
    elif credential == 'tailnet':
        headers['Tailscale-User-Login'] = TAILNET_USER
    first = client.get('/api/v1/outline', headers=headers)
    assert first.status_code == 200
    assert first.json()['can_write'] is can_write
    assert 'set-cookie' not in first.headers
    if conditional:
        headers['If-None-Match'] = first.headers['etag']
    response = client.get('/api/v1/outline', headers=headers)
    assert response.status_code == (304 if conditional else 200)
    assert 'set-cookie' not in response.headers


@pytest.mark.parametrize('conditional', [False, True])
def test_outline_renewal_peer(monkeypatch, renewal_outline, conditional):
    from fastapi import FastAPI

    origin = 'https://peer.example.test:5555'
    monkeypatch.setenv('HERMES_OUTLINE_PEER_URL', origin)
    app = FastAPI()
    app.router = api.app.router
    app.user_middleware = list(api.app.user_middleware)
    with TestClient(app, base_url='https://hermes.test', follow_redirects=False) as peer_client:
        login = peer_client.post('/login', data={'token': TOKEN})
        first = peer_client.get('/api/v1/outline')
        headers = {'Origin': origin}
        if conditional:
            headers['If-None-Match'] = first.headers['etag']
        response = peer_client.get('/api/v1/outline', headers=headers)
    assert response.status_code == (304 if conditional else 200)
    assert response.headers['access-control-allow-origin'] == origin
    assert response.headers['access-control-allow-credentials'] == 'true'
    assert_renewal_cookie(response, login)


@pytest.mark.parametrize('method,path', [
    ('GET', '/m'), ('GET', '/m/outline.js'), ('GET', '/m/outline.css'),
    ('GET', '/api/v1/outline/later'), ('GET', '/api/v1/outline/tasks/fixture'),
    ('POST', '/api/v1/outline/tasks'),
])
def test_outline_renewal_only_snapshot(client, renewal_outline, method, path):
    client.post('/login', data={'token': TOKEN})
    response = client.request(method, path, headers={'X-Hermes-CSRF': '1'},
                              json={'title': 'Fixture', 'horizon': 'week'} if method == 'POST' else None)
    assert response.status_code == 200
    assert 'set-cookie' not in response.headers
