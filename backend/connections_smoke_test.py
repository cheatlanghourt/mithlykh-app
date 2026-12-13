"""Run in API container. Three synthetic users, cleanup in finally."""
import json, os, secrets, urllib.request, urllib.error, urllib.parse
import psycopg
BASE='http://127.0.0.1:8000'
prefix='conn_'+secrets.token_hex(6)
users=[prefix+str(i) for i in range(3)]
password=secrets.token_urlsafe(24)
def call(path, expected, method='GET', data=None, token=None, headers=None):
    h={'Content-Type':'application/json',**(headers or {})}
    if token: h['Authorization']='Bearer '+token
    req=urllib.request.Request(BASE+path,data=None if data is None else json.dumps(data).encode(),headers=h,method=method)
    try:
        with urllib.request.urlopen(req,timeout=20) as r: status,body,rh=r.status,r.read(),r.headers
    except urllib.error.HTTPError as e: status,body,rh=e.code,e.read(),e.headers
    assert status==expected,f'{method} {path}: expected {expected}, got {status}: {body[:300]}'
    print(f'PASS {method} {path} HTTP {status}')
    return (json.loads(body) if body else None),rh
try:
    ids=[]; tokens=[]
    for u in users:
        ids.append(call('/api/auth/register',201,'POST',dict(username=u,password=password,display_name='មិត្ត '+u))[0]['id'])
        tokens.append(call('/api/auth/login',200,'POST',dict(username=u,password=password))[0]['access_token'])
    a,b,c=tokens; A,B,C=ids
    def get(view,token): return call('/api/people?view='+view,200,token=token)[0]['items']
    def action(target,act,token,status=200): return call(f'/api/people/{target}/friend',status,'POST',{'action':act},token)[0]
    def follow(target,token,method='PUT',status=200): return call(f'/api/people/{target}/follow',status,method,token=token)[0]
    call('/api/people?q='+prefix,401)
    result=call('/api/people?q='+prefix,200,token=a)[0]['items']; assert {x['id'] for x in result}=={B,C}
    assert all('password_hash' not in x and 'token_hash' not in x for x in result)
    result=call('/api/people?q='+prefix+'&limit=1',200,token=a)[0]; assert result['next_cursor']==C
    assert call('/api/people?q='+prefix+'&before='+str(C),200,token=a)[0]['items'][0]['id']==B
    assert B in [x['id'] for x in call('/api/people?q='+urllib.parse.quote('មិត្ត '+users[1]),200,token=a)[0]['items']]
    assert call(f'/api/people/{B}',200,token=a)[0]['username']==users[1]
    follow(A,a,status=422); action(A,'request',a,422); action(9223372036854775807,'request',a,404)
    follow(B,a); follow(B,a); assert [x['id'] for x in get('following',a)]==[B]; assert [x['id'] for x in get('followers',b)]==[A]
    assert action(B,'request',a)['friendship']=='outgoing'; action(B,'request',a,409); action(A,'request',b,409)
    assert [x['id'] for x in get('incoming',b)]==[A]; assert [x['id'] for x in get('outgoing',a)]==[B]
    action(B,'accept',a,409); action(A,'cancel',b,409); action(B,'accept',c,409)
    assert action(A,'accept',b)['friendship']=='friends'; assert [x['id'] for x in get('friends',a)]==[B]; assert [x['id'] for x in get('friends',b)]==[A]
    action(A,'unfriend',b); assert not get('friends',a); assert [x['id'] for x in get('following',a)]==[B]
    follow(B,a,'DELETE',204); assert not get('following',a)
    action(B,'request',a); action(A,'decline',b); assert not get('outgoing',a)
    action(B,'request',a); action(B,'cancel',a); assert not get('incoming',b)
    # Cookie authorization and origin checks are inherited by new mutations.
    origin={'Origin':BASE,'X-Mithly-Web':'1'}
    _,rh=call('/api/auth/login',200,'POST',dict(username=users[0],password=password),headers=origin)
    ch={'Cookie':rh['Set-Cookie'].split(';')[0]}
    call(f'/api/people/{B}/follow',403,'PUT',headers=ch)
    call(f'/api/people/{B}/follow',200,'PUT',headers={**ch,**origin})
    call('/api/auth/logout',204,'POST',headers={**ch,**origin})
finally:
    with psycopg.connect(host=os.environ['DB_HOST'],dbname=os.environ['POSTGRES_DB'],user=os.environ['POSTGRES_USER'],password=os.environ['POSTGRES_PASSWORD']) as conn:
        conn.execute('DELETE FROM users WHERE username=ANY(%s)',(users,))
print('ALL CONNECTIONS SMOKE TESTS PASSED')
