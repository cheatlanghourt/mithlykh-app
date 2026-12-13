"""Run inside the API container; creates and removes one synthetic user."""
import json
import secrets
import urllib.request
import urllib.error
import os
import psycopg

BASE = 'http://127.0.0.1:8000'
username = 'test_' + secrets.token_hex(6)
password = secrets.token_urlsafe(24)


def call(path, expected, data=None, token=None, method=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(BASE + path, headers=headers,
                                 data=None if data is None else json.dumps(data).encode(), method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            status, body = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        status, body = exc.code, exc.read()
    assert status == expected, f'{path}: expected {expected}, got {status}'
    print(f'PASS {path} HTTP {status}')
    return json.loads(body) if body else None


try:
    call('/api/health', 200)
    call('/api/auth/me', 401)
    user = call('/api/auth/register', 201, dict(username=username, password=password, display_name='អ្នកសាកល្បង'))
    assert 'password_hash' not in user
    call('/api/auth/register', 409, dict(username=username, password=password, display_name='Test'))
    call('/api/auth/login', 401, dict(username=username, password='incorrect-password-123'))
    token = call('/api/auth/login', 200, dict(username=username, password=password))['access_token']
    assert call('/api/auth/me', 200, token=token)['username'] == username
    call('/api/auth/logout', 204, token=token, method='POST')
    call('/api/auth/me', 401, token=token)
finally:
    with psycopg.connect(host=os.environ['DB_HOST'], dbname=os.environ['POSTGRES_DB'],
                         user=os.environ['POSTGRES_USER'], password=os.environ['POSTGRES_PASSWORD']) as conn:
        conn.execute('DELETE FROM users WHERE username=%s', (username,))
print('ALL SMOKE TESTS PASSED')
