import hashlib
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import psycopg
import redis
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
dummy_hash = ph.hash(secrets.token_urlsafe(32))
cache = redis.Redis.from_url(os.environ['REDIS_URL'], socket_timeout=3, socket_connect_timeout=3)
bearer = HTTPBearer(auto_error=False)


def db():
    return psycopg.connect(host=os.environ['DB_HOST'], dbname=os.environ['POSTGRES_DB'],
                           user=os.environ['POSTGRES_USER'], password=os.environ['POSTGRES_PASSWORD'],
                           connect_timeout=5, row_factory=dict_row)


@asynccontextmanager
async def lifespan(app):
    with db() as conn:
        conn.execute(Path(__file__).with_name('schema.sql').read_text())
    yield


app = FastAPI(title='Mithly DEV API', version='0.4.0', lifespan=lifespan)


@app.middleware('http')
async def no_cache(request: Request, call_next):
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={'detail': 'Invalid request fields'})


class Login(BaseModel):
    username: Annotated[str, Field(min_length=3, max_length=32, pattern=r'^[a-zA-Z0-9_.]+$')]
    password: Annotated[str, Field(min_length=12, max_length=128)]


class Register(Login):
    display_name: Annotated[str, Field(min_length=1, max_length=80)]


def throttle(action, username):
    # Fixed-window limits for this private DEV service. No external IP headers trusted.
    script = 'local n=redis.call("INCR",KEYS[1]); if n==1 then redis.call("EXPIRE",KEYS[1],ARGV[1]) end; return n'
    try:
        global_count = cache.eval(script, 1, f'auth:{action}:global', 60)
        user_count = cache.eval(script, 1, f'auth:{action}:{username}', 300)
    except redis.RedisError:
        raise HTTPException(503, 'Authentication temporarily unavailable')
    if global_count > 60 or user_count > 10:
        raise HTTPException(429, 'Too many attempts', headers={'Retry-After': '300'})


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current_session(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if not credentials or len(credentials.credentials) > 128:
        raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate': 'Bearer'})
    token_hash = digest(credentials.credentials)
    with db() as conn:
        user = conn.execute('''SELECT u.id, u.username, u.display_name, u.created_at FROM users u
            JOIN sessions s ON s.user_id=u.id WHERE s.token_hash=%s AND s.expires_at>now()''',
            (token_hash,)).fetchone()
    if not user:
        raise HTTPException(401, 'Invalid or expired session', headers={'WWW-Authenticate': 'Bearer'})
    return user, token_hash


@app.get('/api/health')
def health():
    try:
        with db() as conn:
            conn.execute('SELECT 1').fetchone()
        cache.ping()
    except (psycopg.Error, redis.RedisError):
        raise HTTPException(503, 'Dependency unavailable')
    return {'status': 'ok', 'database': 'ok', 'redis': 'ok', 'version': '0.4.0'}


@app.post('/api/auth/register', status_code=201)
def register(data: Register):
    username, display_name = data.username.lower(), data.display_name.strip()
    if not display_name:
        raise HTTPException(422, 'Display name is required')
    throttle('register', username)
    password_hash = ph.hash(data.password)
    try:
        with db() as conn:
            return conn.execute('''INSERT INTO users(username,display_name,password_hash)
                VALUES (%s,%s,%s) RETURNING id,username,display_name,created_at''',
                (username, display_name, password_hash)).fetchone()
    except UniqueViolation:
        raise HTTPException(409, 'Username unavailable')


@app.post('/api/auth/login')
def login(data: Login):
    username = data.username.lower()
    throttle('login', username)
    with db() as conn:
        row = conn.execute('SELECT id,password_hash FROM users WHERE username=%s', (username,)).fetchone()
        try:
            verified = ph.verify(row['password_hash'] if row else dummy_hash, data.password)
        except (VerifyMismatchError, VerificationError):
            verified = False
        if not row or not verified:
            raise HTTPException(401, 'Invalid credentials')
        if ph.check_needs_rehash(row['password_hash']):
            conn.execute('UPDATE users SET password_hash=%s WHERE id=%s', (ph.hash(data.password), row['id']))
        token = secrets.token_urlsafe(32)
        conn.execute('DELETE FROM sessions WHERE expires_at<=now()')
        conn.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES (%s,%s,now()+interval '12 hours')",
                     (digest(token), row['id']))
    return {'access_token': token, 'token_type': 'bearer', 'expires_in': 43200}


@app.get('/api/auth/me')
def me(session=Depends(current_session)):
    return session[0]


@app.post('/api/auth/logout', status_code=204)
def logout(session=Depends(current_session)):
    with db() as conn:
        conn.execute('DELETE FROM sessions WHERE token_hash=%s', (session[1],))
    return Response(status_code=204)
