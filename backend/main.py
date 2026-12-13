import hashlib
import json
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import psycopg
import redis
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from fastapi import Depends, FastAPI, HTTPException, Request, Response, Query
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


app = FastAPI(title='Mithly DEV API', version='0.4.2', lifespan=lifespan)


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


COOKIE = '__Host-mithly_session'
EMOJI_ALLOWLIST = frozenset(json.loads(Path(__file__).with_name('emoji_allowlist.json').read_text()))

def web_request(request: Request):
    # Browser-only mutations require a non-simple header and exact same origin.
    host = request.headers.get('host', '')
    origins = {'https://' + host}
    if host.split(':')[0] in ('localhost', '127.0.0.1'):
        origins.add('http://' + host)
    if request.headers.get('x-mithly-web') != '1' or request.headers.get('origin') not in origins:
        raise HTTPException(403, 'Invalid browser origin')


def current_session(request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    token = credentials.credentials if credentials else request.cookies.get(COOKIE)
    if not credentials and token and request.method not in ('GET', 'HEAD', 'OPTIONS'):
        web_request(request)
    if not token or len(token) > 128:
        raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate': 'Bearer'})
    token_hash = digest(token)
    with db() as conn:
        user = conn.execute('''SELECT u.id, u.username, u.display_name, u.bio, u.created_at FROM users u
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
    return {'status': 'ok', 'database': 'ok', 'redis': 'ok', 'version': '0.4.2'}


@app.post('/api/auth/register', status_code=201)
def register(data: Register):
    username, display_name = data.username.lower(), data.display_name.strip()
    if not display_name or '\x00' in display_name:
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
def login(data: Login, request: Request, response: Response):
    browser = request.headers.get('x-mithly-web') == '1'
    if browser:
        web_request(request)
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
    if browser:
        response.set_cookie(COOKIE, token, max_age=43200, httponly=True, secure=True, samesite='strict', path='/')
        return {'expires_in': 43200}
    return {'access_token': token, 'token_type': 'bearer', 'expires_in': 43200}


@app.get('/api/auth/me')
def me(session=Depends(current_session)):
    return session[0]


@app.post('/api/auth/logout', status_code=204)
def logout(session=Depends(current_session)):
    with db() as conn:
        conn.execute('DELETE FROM sessions WHERE token_hash=%s', (session[1],))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path='/', secure=True, httponly=True, samesite='strict')
    return response


class PostInput(BaseModel):
    content: Annotated[str, Field(min_length=1, max_length=3000)]
    visibility: Literal['public', 'private'] = 'public'


class CommentInput(BaseModel):
    content: Annotated[str, Field(min_length=1, max_length=500)]


class ReactionInput(BaseModel):
    emoji: Annotated[str, Field(max_length=40)]


class ProfileInput(BaseModel):
    display_name: Annotated[str, Field(min_length=1, max_length=80)]
    bio: Annotated[str, Field(max_length=200)] = ''


def clean_text(text):
    text = text.strip()
    if not text or '\x00' in text:
        raise HTTPException(422, 'Text is required')
    return text


def limit_write(uid):
    # Per-user limit, shared across API workers.
    script = 'local n=redis.call("INCR",KEYS[1]); if n==1 then redis.call("EXPIRE",KEYS[1],60) end; return n'
    try:
        n = cache.eval(script, 1, f'social:write:{uid}')
    except redis.RedisError:
        raise HTTPException(503, 'Service temporarily unavailable')
    if n > 60:
        raise HTTPException(429, 'Too many requests')


def visible_post(conn, post_id, uid):
    row = conn.execute("SELECT id,user_id FROM posts WHERE id=%s AND (visibility='public' OR user_id=%s) FOR SHARE", (post_id,uid)).fetchone()
    if not row:
        raise HTTPException(404, 'Post not found')
    return row


@app.patch('/api/profile')
def update_profile(data: ProfileInput, session=Depends(current_session)):
    uid = session[0]['id']; limit_write(uid)
    if '\x00' in data.bio:
        raise HTTPException(422, 'Invalid bio')
    with db() as conn:
        return conn.execute('UPDATE users SET display_name=%s,bio=%s WHERE id=%s RETURNING id,username,display_name,bio,created_at', (clean_text(data.display_name),data.bio.strip(),uid)).fetchone()


@app.get('/api/posts')
def list_posts(before: int | None = Query(None, gt=0), limit: int = Query(20, ge=1, le=50), mine: bool = False, session=Depends(current_session)):
    uid=session[0]['id']
    with db() as conn:
        rows = conn.execute('''SELECT p.id,p.user_id,p.content,p.visibility,p.created_at,p.updated_at,
            u.username,u.display_name, (p.user_id=%s) AS mine,
            (SELECT count(*) FROM reactions r WHERE r.post_id=p.id) AS reaction_count,
            (SELECT emoji FROM reactions r WHERE r.post_id=p.id AND r.user_id=%s) AS my_reaction,
            (SELECT count(*) FROM comments c WHERE c.post_id=p.id) AS comment_count
            FROM posts p JOIN users u ON u.id=p.user_id
            WHERE (p.visibility='public' OR p.user_id=%s) AND (NOT %s OR p.user_id=%s)
            AND p.id < %s ORDER BY p.id DESC LIMIT %s''',
            (uid,uid,uid,mine,uid,before or 9223372036854775807,limit+1)).fetchall()
    items=rows[:limit]
    return {'items':items,'next_cursor':items[-1]['id'] if len(rows)>limit else None}


@app.post('/api/posts', status_code=201)
def create_post(data: PostInput, session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid)
    with db() as conn:
        return conn.execute('INSERT INTO posts(user_id,content,visibility) VALUES (%s,%s,%s) RETURNING id,content,visibility,created_at', (uid,clean_text(data.content),data.visibility)).fetchone()


@app.patch('/api/posts/{post_id}')
def edit_post(post_id: int, data: PostInput, session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid)
    with db() as conn:
        row=conn.execute('UPDATE posts SET content=%s,visibility=%s,updated_at=now() WHERE id=%s AND user_id=%s RETURNING id,content,visibility,updated_at', (clean_text(data.content),data.visibility,post_id,uid)).fetchone()
        if not row: raise HTTPException(404,'Post not found')
        return row


@app.delete('/api/posts/{post_id}', status_code=204)
def delete_post(post_id: int, session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid)
    with db() as conn:
        if not conn.execute('DELETE FROM posts WHERE id=%s AND user_id=%s RETURNING id',(post_id,uid)).fetchone():
            raise HTTPException(404,'Post not found')
    return Response(status_code=204)


@app.get('/api/posts/{post_id}/comments')
def list_comments(post_id: int, before: int | None = Query(None, gt=0), limit: int = Query(20,ge=1,le=50), session=Depends(current_session)):
    uid=session[0]['id']
    with db() as conn:
        visible_post(conn,post_id,uid)
        rows=conn.execute('''SELECT c.id,c.content,c.created_at,u.username,u.display_name,(c.user_id=%s) AS mine
        FROM comments c JOIN users u ON u.id=c.user_id WHERE c.post_id=%s AND c.id<%s ORDER BY c.id DESC LIMIT %s''',(uid,post_id,before or 9223372036854775807,limit+1)).fetchall()
    items=rows[:limit]
    return {'items':items,'next_cursor':items[-1]['id'] if len(rows)>limit else None}


@app.post('/api/posts/{post_id}/comments',status_code=201)
def add_comment(post_id: int,data: CommentInput,session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid)
    with db() as conn:
        visible_post(conn,post_id,uid)
        return conn.execute('INSERT INTO comments(post_id,user_id,content) VALUES (%s,%s,%s) RETURNING id,content,created_at',(post_id,uid,clean_text(data.content))).fetchone()


@app.delete('/api/posts/{post_id}/comments/{comment_id}', status_code=204)
def delete_comment(post_id:int,comment_id:int,session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid)
    with db() as conn:
        post=visible_post(conn,post_id,uid)
        if not conn.execute('DELETE FROM comments WHERE id=%s AND post_id=%s AND (user_id=%s OR %s=%s) RETURNING id',(comment_id,post_id,uid,post['user_id'],uid)).fetchone():
            raise HTTPException(404,'Comment not found')
    return Response(status_code=204)


@app.put('/api/posts/{post_id}/reaction')
def react(post_id:int,data:ReactionInput,session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid)
    if data.emoji and data.emoji not in EMOJI_ALLOWLIST:
        raise HTTPException(422,'Invalid reaction')
    with db() as conn:
        visible_post(conn,post_id,uid)
        if data.emoji:
            conn.execute('INSERT INTO reactions(post_id,user_id,emoji) VALUES (%s,%s,%s) ON CONFLICT(post_id,user_id) DO UPDATE SET emoji=excluded.emoji',(post_id,uid,data.emoji))
        else:
            conn.execute('DELETE FROM reactions WHERE post_id=%s AND user_id=%s',(post_id,uid))
        count=conn.execute('SELECT count(*) AS n FROM reactions WHERE post_id=%s',(post_id,)).fetchone()['n']
    return {'my_reaction':data.emoji,'reaction_count':count}
