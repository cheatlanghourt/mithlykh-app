import asyncio
import time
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
from fastapi import Depends, FastAPI, HTTPException, Request, Response, Query, UploadFile, File, Form
from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from pydantic import BaseModel, Field
from media_utils import LIMITS, EXTENSIONS, MiB, validate_media, byte_range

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


app = FastAPI(title='Mithly DEV API', version='0.6.0', lifespan=lifespan)


@app.middleware('http')
async def no_cache(request: Request, call_next):
    if request.method == "POST" and request.url.path == "/api/media/posts":
        length = request.headers.get("content-length", "")
        if not length.isdigit() or len(length)>10:
            return JSONResponse(status_code=411, content={"detail":"Content-Length required"})
        if int(length)>21*MiB:
            return JSONResponse(status_code=413, content={"detail":"Upload too large"})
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
    return {'status': 'ok', 'database': 'ok', 'redis': 'ok', 'version': '0.6.0'}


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
            ARRAY(SELECT r.emoji FROM reactions r WHERE r.post_id=p.id GROUP BY r.emoji ORDER BY count(*) DESC,r.emoji LIMIT 3) AS reaction_icons,
            (SELECT emoji FROM reactions r WHERE r.post_id=p.id AND r.user_id=%s) AS my_reaction,
            (SELECT count(*) FROM comments c WHERE c.post_id=p.id) AS comment_count,
            m.media_type, m.byte_size
            FROM posts p JOIN users u ON u.id=p.user_id LEFT JOIN post_media m ON m.post_id=p.id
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
        icons=conn.execute('SELECT emoji FROM reactions WHERE post_id=%s GROUP BY emoji ORDER BY count(*) DESC,emoji LIMIT 3',(post_id,)).fetchall()
    return {'my_reaction':data.emoji,'reaction_count':count,'reaction_icons':[r['emoji'] for r in icons]}


@app.post('/api/media/posts', status_code=201)
def create_media_post(file: Annotated[UploadFile, File()], content: Annotated[str, Form(min_length=1,max_length=3000)],
                      visibility: Annotated[Literal['public','private'], Form()] = 'public', session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid)
    content=clean_text(content)
    kind=(file.content_type or '').split(';',1)[0].lower()
    if kind not in LIMITS: raise HTTPException(415,'Unsupported media type')
    data=file.file.read(LIMITS[kind]+1)
    try:
        validate_media(kind,data)
    except OverflowError as exc:
        raise HTTPException(413,str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc
    with db() as conn:
        # Serialize quota checks and inserts; deletion can only free space.
        conn.execute('SELECT pg_advisory_xact_lock(430042)')
        usage=conn.execute('''SELECT coalesce(sum(m.byte_size),0) AS total, coalesce(sum(m.byte_size) FILTER (WHERE p.user_id=%s),0) AS owned FROM post_media m JOIN posts p ON p.id=m.post_id''',(uid,)).fetchone()
        if usage['owned']+len(data)>64*MiB or usage['total']+len(data)>512*MiB:
            raise HTTPException(413,'Media storage quota reached')
        row=conn.execute('INSERT INTO posts(user_id,content,visibility) VALUES (%s,%s,%s) RETURNING id,content,visibility,created_at',(uid,content,visibility)).fetchone()
        conn.execute('INSERT INTO post_media(post_id,media_type,data) VALUES (%s,%s,%s)',(row['id'],kind,data))
    return {**row,'media_type':kind,'byte_size':len(data)}


@app.api_route('/api/media/{post_id}',methods=['GET','HEAD'])
def get_media(post_id:int,request:Request,session=Depends(current_session)):
    with db() as conn:
        visible_post(conn,post_id,session[0]['id'])
        meta=conn.execute('SELECT media_type,byte_size FROM post_media WHERE post_id=%s',(post_id,)).fetchone()
        if not meta: raise HTTPException(404,'Media not found')
        size=meta['byte_size']; kind=meta['media_type']
        headers={'Accept-Ranges':'bytes','Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff',
                 'Content-Disposition':f'inline; filename="mithly-media.{EXTENSIONS[kind]}"'}
        try:
            requested=byte_range(request.headers.get('range'),size)
        except ValueError:
            return Response(status_code=416,headers={**headers,'Content-Range':f'bytes */{size}'})
        start,end=requested or (0,size-1)
        headers['Content-Length']=str(end-start+1)
        if requested: headers['Content-Range']=f'bytes {start}-{end}/{size}'
        data=b'' if request.method=='HEAD' else conn.execute('SELECT substring(data FROM %s FOR %s) AS chunk FROM post_media WHERE post_id=%s',(start+1,end-start+1,post_id)).fetchone()['chunk']
        return Response(content=data,media_type=kind,status_code=206 if requested else 200,headers=headers)

# v0.5.0: member-only directory and relationship operations.
PEOPLE_SELECT = '''SELECT u.id,u.username,u.display_name,u.bio,
 (f.follower_id IS NOT NULL) AS following,
 (r.follower_id IS NOT NULL) AS follows_you,
 CASE WHEN fr.status='accepted' THEN 'friends'
      WHEN fr.requester_id=%(uid)s THEN 'outgoing'
      WHEN fr.status='pending' THEN 'incoming' ELSE 'none' END AS friendship
 FROM users u
 LEFT JOIN follows f ON f.follower_id=%(uid)s AND f.followed_id=u.id
 LEFT JOIN follows r ON r.follower_id=u.id AND r.followed_id=%(uid)s
 LEFT JOIN friendships fr ON fr.low_id=least(u.id,%(uid)s) AND fr.high_id=greatest(u.id,%(uid)s)
 WHERE u.id<>%(uid)s'''
PEOPLE_FILTERS = {'search': " AND (strpos(lower(u.username),lower(%(q)s))>0 OR strpos(lower(u.display_name),lower(%(q)s))>0)",
 'friends': " AND fr.status='accepted'", 'incoming': " AND fr.status='pending' AND fr.requester_id<>%(uid)s",
 'outgoing': " AND fr.status='pending' AND fr.requester_id=%(uid)s", 'followers': ' AND r.follower_id IS NOT NULL',
 'following': ' AND f.follower_id IS NOT NULL'}


def people_limit(uid):
    script = 'local n=redis.call("INCR",KEYS[1]); if n==1 then redis.call("EXPIRE",KEYS[1],60) end; return n'
    try:
        n=cache.eval(script,1,f'people:read:{uid}')
    except redis.RedisError:
        raise HTTPException(503,'Service temporarily unavailable')
    if n>120: raise HTTPException(429,'Too many requests')


@app.get('/api/people')
def people(view: Literal['search','friends','incoming','outgoing','followers','following']='search',
           q: str=Query('',max_length=80), before: int | None=Query(None,gt=0,le=9223372036854775807),
           limit: int=Query(20,ge=1,le=50), session=Depends(current_session)):
    uid=session[0]['id']; people_limit(uid); q=q.strip()
    if '\x00' in q: raise HTTPException(422,'Invalid search')
    if view=='search' and len(q)<2: return {'items':[],'next_cursor':None}
    with db() as conn:
        rows=conn.execute(PEOPLE_SELECT+PEOPLE_FILTERS[view]+ ' AND u.id<%(before)s ORDER BY u.id DESC LIMIT %(limit)s',
            {'uid':uid,'q':q,'before':before or 9223372036854775807,'limit':limit+1}).fetchall()
    items=rows[:limit]
    return {'items':items,'next_cursor':items[-1]['id'] if len(rows)>limit else None}


def target_member(conn,uid,target):
    if target==uid: raise HTTPException(422,'Cannot connect to yourself')
    if not 0<target<=9223372036854775807: raise HTTPException(404,'Member not found')
    if not conn.execute('SELECT id FROM users WHERE id=%s FOR KEY SHARE',(target,)).fetchone():
        raise HTTPException(404,'Member not found')


@app.get('/api/people/{target}')
def member(target:int,session=Depends(current_session)):
    uid=session[0]['id']; people_limit(uid)
    with db() as conn:
        target_member(conn,uid,target)
        return conn.execute(PEOPLE_SELECT+' AND u.id=%(target)s',{'uid':uid,'target':target}).fetchone()


@app.put('/api/people/{target}/follow')
def follow(target:int,session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid)
    with db() as conn:
        target_member(conn,uid,target)
        conn.execute('INSERT INTO follows(follower_id,followed_id) VALUES (%s,%s) ON CONFLICT DO NOTHING',(uid,target))
    return {'following':True}


@app.delete('/api/people/{target}/follow',status_code=204)
def unfollow(target:int,session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid)
    with db() as conn:
        target_member(conn,uid,target)
        conn.execute('DELETE FROM follows WHERE follower_id=%s AND followed_id=%s',(uid,target))
    return Response(status_code=204)


class FriendAction(BaseModel):
    action: Literal['request','accept','decline','cancel','unfriend']


@app.post('/api/people/{target}/friend')
def friend_action(target:int,data:FriendAction,session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid)
    with db() as conn:
        target_member(conn,uid,target)
        lo,hi=sorted((uid,target)); pair=(lo,hi)
        # Unique pair prevents duplicate and crossing requests. Conditional writes enforce actor and state.
        if data.action=='request':
            row=conn.execute('INSERT INTO friendships(low_id,high_id,requester_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING status',(*pair,uid)).fetchone()
            if not row: raise HTTPException(409,'Relationship already exists; refresh list')
            result='outgoing'
        elif data.action=='accept':
            row=conn.execute("UPDATE friendships SET status='accepted',updated_at=now() WHERE low_id=%s AND high_id=%s AND status='pending' AND requester_id=%s RETURNING status",(*pair,target)).fetchone()
            result='friends'
        elif data.action=='decline':
            row=conn.execute("DELETE FROM friendships WHERE low_id=%s AND high_id=%s AND status='pending' AND requester_id=%s RETURNING status",(*pair,target)).fetchone()
            result='none'
        elif data.action=='cancel':
            row=conn.execute("DELETE FROM friendships WHERE low_id=%s AND high_id=%s AND status='pending' AND requester_id=%s RETURNING status",(*pair,uid)).fetchone()
            result='none'
        else:
            row=conn.execute("DELETE FROM friendships WHERE low_id=%s AND high_id=%s AND status='accepted' RETURNING status",pair).fetchone()
            result='none'
        if not row: raise HTTPException(409,'Action not allowed for current relationship')
    return {'friendship':result}

# v0.6.0: accepted friends only; unfriend immediately blocks future reads/sends.
class MessageInput(BaseModel):
    content: Annotated[str, Field(min_length=1, max_length=2000)]


def chat_pair(conn, uid, peer):
    if uid == peer or not 0 < peer <= 9223372036854775807:
        raise HTTPException(404, 'Conversation unavailable')
    pair = tuple(sorted((uid, peer)))
    # Serialize sends within a pair, so committed IDs cannot appear out of order.
    if not conn.execute("SELECT 1 FROM friendships WHERE low_id=%s AND high_id=%s AND status='accepted' FOR UPDATE", pair).fetchone():
        raise HTTPException(404, 'Conversation unavailable')
    return pair


CHAT_PAIR_SQL = 'LEAST(sender_id,recipient_id)=%s AND GREATEST(sender_id,recipient_id)=%s'
CHAT_FIELDS = 'id,sender_id,recipient_id,content,created_at'


@app.get('/api/chat/{peer}/messages')
def chat_history(peer: int, before: int | None=Query(None,gt=0,le=9223372036854775807),
                 after: int | None=Query(None,gt=0,le=9223372036854775807),
                 limit: int=Query(30,ge=1,le=50), session=Depends(current_session)):
    uid=session[0]['id']; people_limit(uid)
    if before is not None and after is not None:
        raise HTTPException(422, 'Choose one cursor')
    with db() as conn:
        pair=chat_pair(conn,uid,peer)
        if after is not None:
            rows=conn.execute(f'SELECT {CHAT_FIELDS} FROM direct_messages WHERE {CHAT_PAIR_SQL} AND id>%s ORDER BY id ASC LIMIT %s',(*pair,after,limit+1)).fetchall()
            return {'items':rows[:limit],'has_more':len(rows)>limit}
        rows=conn.execute(f'SELECT {CHAT_FIELDS} FROM direct_messages WHERE {CHAT_PAIR_SQL} AND id<%s ORDER BY id DESC LIMIT %s',(*pair,before or 9223372036854775807,limit+1)).fetchall()
        return {'items':list(reversed(rows[:limit])),'has_more':len(rows)>limit}


@app.post('/api/chat/{peer}/messages',status_code=201)
def chat_send(peer:int,data:MessageInput,session=Depends(current_session)):
    uid=session[0]['id']; limit_write(uid); content=clean_text(data.content)
    with db() as conn:
        chat_pair(conn,uid,peer)
        return conn.execute(f'INSERT INTO direct_messages(sender_id,recipient_id,content) VALUES (%s,%s,%s) RETURNING {CHAT_FIELDS}',(uid,peer,content)).fetchone()


# Bounded DEV WebSocket connections. The database is authoritative, Redis TTL keys
# represent active conversation presence only, not site-wide online status.
chat_slots=asyncio.Semaphore(24)


def chat_snapshot(token_hash, peer, typing=False):
    with db() as conn:
        session=conn.execute('SELECT user_id FROM sessions WHERE token_hash=%s AND expires_at>now()', (token_hash,)).fetchone()
        if not session: raise HTTPException(401,'Session expired')
        uid=session['user_id']; pair=chat_pair(conn,uid,peer)
        latest=conn.execute(f'SELECT max(id) AS latest FROM direct_messages WHERE {CHAT_PAIR_SQL}',pair).fetchone()['latest'] or 0
    key=f'chat:{uid}:{peer}'; other=f'chat:{peer}:{uid}'
    with cache.pipeline() as pipe:
        pipe.set(key+':active',1,ex=12)
        if typing: pipe.set(key+':typing',1,ex=5)
        pipe.exists(other+':active'); pipe.exists(other+':typing')
        results=pipe.execute()
    return {'latest':latest,'active':bool(results[-2]),'typing':bool(results[-1])}


@app.websocket('/api/chat/{peer}/ws')
async def chat_ws(ws:WebSocket,peer:int):
    host=ws.headers.get('host',''); origin=ws.headers.get('origin','')
    origins={'https://'+host}
    if host.split(':')[0] in ('localhost','127.0.0.1'): origins.add('http://'+host)
    token=ws.cookies.get(COOKIE)
    if origin not in origins or not token or len(token)>128 or chat_slots.locked():
        await ws.close(code=1008); return
    await chat_slots.acquire()
    accepted=False
    try:
        token_hash=digest(token)
        snapshot=await run_in_threadpool(chat_snapshot,token_hash,peer)
        await ws.accept(); accepted=True
        await ws.send_json(snapshot)
        while True:
            # Cap work per socket even when a client sends typing events rapidly.
            start=time.monotonic(); typing=False
            try:
                value=await asyncio.wait_for(ws.receive_text(),timeout=2.0)
                if value not in ('typing','ping'):
                    await ws.close(code=1008); return
                typing=value=='typing'
            except asyncio.TimeoutError: pass
            await asyncio.sleep(max(0,2.0-(time.monotonic()-start)))
            snapshot=await run_in_threadpool(chat_snapshot,token_hash,peer,typing)
            await ws.send_json(snapshot)
    except WebSocketDisconnect: pass
    except HTTPException:
        await ws.close(code=1008)
    except (redis.RedisError,psycopg.Error):
        await ws.close(code=1013 if accepted else 1008)
    finally:
        chat_slots.release()
