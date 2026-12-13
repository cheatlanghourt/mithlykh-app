"""Run inside API container: verifies upload, permissions, byte ranges and cleanup."""
import io, json, os, secrets, urllib.request, urllib.error, base64
from pathlib import Path
from PIL import Image
import psycopg
BASE='http://127.0.0.1:8000'
users=['media_'+secrets.token_hex(6) for _ in range(2)]
password=secrets.token_urlsafe(24)

def call(path, expected, method='GET', data=None, token=None, headers=None):
    h={'Content-Type':'application/json',**(headers or {})}
    if token: h['Authorization']='Bearer '+token
    if isinstance(data,dict): data=json.dumps(data).encode()
    req=urllib.request.Request(BASE+path,data=data,headers=h,method=method)
    try:
        with urllib.request.urlopen(req,timeout=30) as r: status,body,rh=r.status,r.read(),r.headers
    except urllib.error.HTTPError as e: status,body,rh=e.code,e.read(),e.headers
    assert status==expected, f'{method} {path}: expected {expected}, got {status}: {body[:300]}'
    print(f'PASS {method} {path} HTTP {status}')
    return body,rh

def upload(token, data, kind='image/png', visibility='public', expected=201):
    boundary='mithly'+secrets.token_hex(12)
    parts=[]
    for k,v in {'content':'Media test','visibility':visibility}.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="test.bin"\r\nContent-Type: {kind}\r\n\r\n'.encode()+data+b'\r\n')
    parts.append(f'--{boundary}--\r\n'.encode())
    body,_=call('/api/media/posts',expected,'POST',b''.join(parts),token,{'Content-Type':'multipart/form-data; boundary='+boundary})
    return json.loads(body)

try:
    tokens=[]
    for u in users:
        call('/api/auth/register',201,'POST',dict(username=u,password=password,display_name='Media Tester'))
        tokens.append(json.loads(call('/api/auth/login',200,'POST',dict(username=u,password=password))[0])['access_token'])
    a,b=tokens
    buf=io.BytesIO(); Image.new('RGB',(16,16),'blue').save(buf,'PNG'); png=buf.getvalue()
    upload(a,b'<html>bad</html>',expected=422)
    upload(a,b'<svg/>','image/svg+xml',expected=415)
    upload(a,b'x'*(5*1024*1024+1),expected=413)
    for kind,encoded in json.loads(Path(__file__).with_name('media_test_fixtures.json').read_text()).items():
        sample=base64.b64decode(encoded); pid=upload(a,sample,kind)['id']
        body,headers=call(f'/api/media/{pid}',200,token=b); assert body==sample and headers['Content-Type']==kind
        assert call(f'/api/media/{pid}',206,token=b,headers={'Range':'bytes=0-7'})[0]==sample[:8]
        call(f'/api/posts/{pid}',204,'DELETE',token=a)
    public=upload(a,png)['id']; private=upload(a,png,visibility='private')['id']
    items=json.loads(call('/api/posts',200,token=b)[0])['items']; found=next(p for p in items if p['id']==public); assert found['media_type']=='image/png' and found['byte_size']==len(png) and private not in [p['id'] for p in items]
    call(f'/api/media/{public}',401)
    call(f'/api/media/{private}',404,token=b)
    assert call(f'/api/media/{private}',200,token=a)[0]==png
    body,headers=call(f'/api/media/{public}',200,token=b); assert body==png and headers['Content-Type']=='image/png'
    body,headers=call(f'/api/media/{public}',206,token=b,headers={'Range':'bytes=0-7'}); assert body==png[:8] and headers['Content-Range']==f'bytes 0-7/{len(png)}'
    call(f'/api/media/{public}',416,token=b,headers={'Range':'bytes=999999-'})
    _,headers=call(f'/api/media/{public}',200,'HEAD',token=b); assert int(headers['Content-Length'])==len(png)
    call(f'/api/posts/{public}',200,'PATCH',dict(content='Now private',visibility='private'),a)
    call(f'/api/media/{public}',404,token=b)
    call(f'/api/posts/{public}',204,'DELETE',token=a)
    call(f'/api/media/{public}',404,token=a)
    with psycopg.connect(host=os.environ['DB_HOST'],dbname=os.environ['POSTGRES_DB'],user=os.environ['POSTGRES_USER'],password=os.environ['POSTGRES_PASSWORD']) as conn:
        assert conn.execute('SELECT count(*) FROM post_media WHERE post_id=%s',(public,)).fetchone()[0]==0
finally:
    with psycopg.connect(host=os.environ['DB_HOST'],dbname=os.environ['POSTGRES_DB'],user=os.environ['POSTGRES_USER'],password=os.environ['POSTGRES_PASSWORD']) as conn:
        conn.execute('DELETE FROM users WHERE username=ANY(%s)',(users,))
print('ALL MEDIA SMOKE TESTS PASSED')
