"""Run inside the API container. Two synthetic users; cleanup cascades."""
import json, os, secrets, urllib.request, urllib.error
import psycopg
BASE='http://127.0.0.1:8000'
users=['test_'+secrets.token_hex(6) for _ in range(2)]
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
    tokens=[]
    for u in users:
        call('/api/auth/register',201,'POST',dict(username=u,password=password,display_name='អ្នកសាកល្បង'))
        tokens.append(call('/api/auth/login',200,'POST',dict(username=u,password=password))[0]['access_token'])
    a,b=tokens
    call('/api/posts',401)
    call('/api/profile',200,'PATCH',dict(display_name='Tester A',bio='សួស្តី'),a)
    public=call('/api/posts',201,'POST',dict(content='Hello ខ្មែរ',visibility='public'),a)[0]['id']
    private=call('/api/posts',201,'POST',dict(content='Private',visibility='private'),a)[0]['id']
    items=call('/api/posts',200,token=b)[0]['items']; assert public in [p['id'] for p in items] and private not in [p['id'] for p in items]
    items=call('/api/posts?mine=true',200,token=a)[0]['items'];assert {public,private}<={p['id'] for p in items}
    page=call('/api/posts?limit=1&mine=true',200,token=a)[0];assert page['next_cursor']==private
    assert call('/api/posts?limit=1&mine=true&before='+str(private),200,token=a)[0]['items'][0]['id']==public
    call(f'/api/posts/{private}/comments',404,token=b)
    call(f'/api/posts/{private}/reaction',404,'PUT',{'emoji':'👍'},b)
    call(f'/api/posts/{public}',404,'PATCH',dict(content='Unauthorized'),b)
    call(f'/api/posts/{public}',404,'DELETE',token=b)
    call(f'/api/posts/{public}',200,'PATCH',dict(content='Updated',visibility='public'),a)
    comment=call(f'/api/posts/{public}/comments',201,'POST',{'content':'សួស្តី'},b)[0]['id']
    assert call(f'/api/posts/{public}/comments',200,token=a)[0]['items'][0]['id']==comment
    call(f'/api/posts/{public}/reaction',422,'PUT',{'emoji':'not emoji'},b)
    r=call(f'/api/posts/{public}/reaction',200,'PUT',{'emoji':'❤️'},b)[0]; assert r['reaction_count']==1 and r['reaction_icons']==['❤️']
    assert next(p for p in call('/api/posts',200,token=a)[0]['items'] if p['id']==public)['reaction_icons']==['❤️']
    assert call(f'/api/posts/{public}/reaction',200,'PUT',{'emoji':'👍'},b)[0]['reaction_count']==1
    r=call(f'/api/posts/{public}/reaction',200,'PUT',{'emoji':''},b)[0]; assert r['reaction_count']==0 and r['reaction_icons']==[]
    call(f'/api/posts/{public}/comments/{comment}',204,'DELETE',token=b)
    call(f'/api/posts/{public}',204,'DELETE',token=a)
    # Cookie login, no token in response, and CSRF rejection.
    origin={'Origin':BASE,'X-Mithly-Web':'1'}
    result,rh=call('/api/auth/login',200,'POST',dict(username=users[0],password=password),headers=origin)
    cookie=rh['Set-Cookie']; assert 'access_token' not in result and all(x.lower() in cookie.lower() for x in ['HttpOnly','Secure','SameSite=strict'])
    ch={'Cookie':cookie.split(';')[0]}
    call('/api/auth/me',200,headers=ch)
    call('/api/posts',403,'POST',{'content':'CSRF'},headers=ch)
    call('/api/auth/logout',204,'POST',headers={**ch,**origin})
    call('/api/auth/me',401,headers=ch)
finally:
    with psycopg.connect(host=os.environ['DB_HOST'],dbname=os.environ['POSTGRES_DB'],user=os.environ['POSTGRES_USER'],password=os.environ['POSTGRES_PASSWORD']) as conn:
        conn.execute('DELETE FROM users WHERE username=ANY(%s)',(users,))
print('ALL SOCIAL SMOKE TESTS PASSED')
