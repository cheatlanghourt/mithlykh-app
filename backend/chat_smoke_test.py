"""Live API/DB/WebSocket test. Synthetic accounts removed in finally."""
import json, os, secrets, urllib.request, urllib.error, time
import psycopg
from websockets.sync.client import connect
from websockets.exceptions import InvalidStatus, ConnectionClosed
BASE='http://127.0.0.1:8000'
prefix='chat_'+secrets.token_hex(6)
users=[prefix+str(i) for i in range(3)]
pw=secrets.token_urlsafe(24)

def call(path, expected, method='GET', data=None, token=None, headers=None):
    h={'Content-Type':'application/json',**(headers or {})}
    if token: h['Authorization']='Bearer '+token
    req=urllib.request.Request(BASE+path,data=None if data is None else json.dumps(data).encode(),headers=h,method=method)
    try:
        with urllib.request.urlopen(req,timeout=20) as r: status,body,rh=r.status,r.read(),r.headers
    except urllib.error.HTTPError as e: status,body,rh=e.code,e.read(),e.headers
    assert status==expected, f'{method} {path}: {status} != {expected}: {body[:200]}'
    print(f'PASS {method} {path} HTTP {status}')
    return (json.loads(body) if body else None),rh


def ws(peer,cookie,origin=BASE):
    return connect(f'ws://127.0.0.1:8000/api/chat/{peer}/ws',origin=origin,additional_headers={'Cookie':cookie},open_timeout=10,close_timeout=3)


def denied(peer,cookie,origin=BASE):
    try:
        with ws(peer,cookie,origin): raise AssertionError('WebSocket unexpectedly accepted')
    except InvalidStatus as e: assert e.response.status_code==403
    print('PASS WebSocket handshake denied')


def wait_state(socket,check):
    deadline=time.monotonic()+12
    while time.monotonic()<deadline:
        value=json.loads(socket.recv(timeout=5))
        if check(value): return value
    raise AssertionError('WebSocket update not received')

try:
    ids=[]; tokens=[]; cookies=[]
    for name in users:
        ids.append(call('/api/auth/register',201,'POST',dict(username=name,password=pw,display_name='Chat '+name))[0]['id'])
        tokens.append(call('/api/auth/login',200,'POST',dict(username=name,password=pw))[0]['access_token'])
        _,rh=call('/api/auth/login',200,'POST',dict(username=name,password=pw),headers={'Origin':BASE,'X-Mithly-Web':'1'})
        cookies.append(rh['Set-Cookie'].split(';')[0])
    A,B,C=ids; a,b,c=tokens; ca,cb,cc=cookies
    path=lambda peer:f'/api/chat/{peer}/messages'
    call(path(B),401); call(path(B),404,token=a); call(path(B),404,'POST',{'content':'no'},a)
    denied(B,ca); denied(B,''); denied(B,ca,'https://wrong.example')
    call(f'/api/people/{B}/friend',200,'POST',{'action':'request'},a)
    call(path(B),404,token=a)
    call(f'/api/people/{A}/friend',200,'POST',{'action':'accept'},b)
    call(path(A),404,token=c); denied(A,cc)
    call(path(B),403,'POST',{'content':'bad origin'},headers={'Cookie':ca})
    call(path(B),422,'POST',{'content':'   '},a)
    call(path(B),422,'POST',{'content':'x'*2001},a)
    with ws(B,ca) as wa, ws(A,cb) as wb:
        wait_state(wa,lambda x:x['active']); wait_state(wb,lambda x:x['active'])
        wa.send('typing'); wait_state(wb,lambda x:x['typing']); print('PASS WebSocket typing and chat presence')
        m=call(path(B),201,'POST',{'content':'សួស្តី <script>text</script>'},a)[0]
        wait_state(wb,lambda x:x['latest']==m['id']); print('PASS WebSocket new-message signal')
        n=call(path(A),201,'POST',{'content':'Hello 😊'},b)[0]
        assert call(path(B),200,token=a)[0]['items']==[m,n]
        assert call(path(A)+'?limit=1',200,token=b)[0]['items']==[n]
        assert call(path(A)+f'?before={n["id"]}',200,token=b)[0]['items']==[m]
        assert call(path(A)+f'?after={m["id"]}',200,token=b)[0]['items']==[n]
        call(path(A),404,token=c)
        call(f'/api/people/{B}/friend',200,'POST',{'action':'unfriend'},a)
        call(path(B),404,token=a); call(path(A),404,'POST',{'content':'no'},b)
        deadline=time.monotonic()+10
        try:
            while time.monotonic()<deadline: wa.recv(timeout=4)
            raise AssertionError('Socket not closed on unfriend')
        except ConnectionClosed: print('PASS WebSocket revoked on unfriend')
    # Re-friending restores history (documented policy), logout revokes socket.
    call(f'/api/people/{B}/friend',200,'POST',{'action':'request'},a)
    call(f'/api/people/{A}/friend',200,'POST',{'action':'accept'},b)
    assert len(call(path(B),200,token=a)[0]['items'])==2
    with ws(B,ca) as wa:
        wa.recv(timeout=5)
        call('/api/auth/logout',204,'POST',headers={'Cookie':ca,'Origin':BASE,'X-Mithly-Web':'1'})
        try:
            for _ in range(4): wa.recv(timeout=4)
            raise AssertionError('Socket not closed on logout')
        except ConnectionClosed: print('PASS WebSocket revoked on logout')
    denied(B,ca)
finally:
    with psycopg.connect(host=os.environ['DB_HOST'],dbname=os.environ['POSTGRES_DB'],user=os.environ['POSTGRES_USER'],password=os.environ['POSTGRES_PASSWORD']) as conn:
        conn.execute('DELETE FROM users WHERE username=ANY(%s)',(users,))
print('ALL CHAT SMOKE TESTS PASSED')
