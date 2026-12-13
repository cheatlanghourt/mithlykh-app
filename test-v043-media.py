"""Local unit and mocked-browser checks. Requires Pillow and Playwright/Chromium."""
import io, json, sys, os
from pathlib import Path
from urllib.parse import urlsplit
from PIL import Image
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'backend'))
from media_utils import validate_media, byte_range
buf=io.BytesIO(); Image.new('RGB',(12,12),'blue').save(buf,'PNG'); png=buf.getvalue()
validate_media('image/png',png)
for kind,data,exc in [('image/png',b'<html>',ValueError),('image/jpeg',png,ValueError),('image/svg+xml',b'<svg>',ValueError),('image/png',b'x'*(5*1024*1024+1),OverflowError)]:
    try: validate_media(kind,data)
    except exc: pass
    else: raise AssertionError(kind)
assert byte_range('bytes=0-7',10)==(0,7) and byte_range('bytes=-4',10)==(6,9) and byte_range('bytes=8-',10)==(8,9) and byte_range(None,10) is None
for value in ['bytes=10-','bytes=8-2','bytes=1-3,5-7','bytes=-0']:
    try: byte_range(value,10)
    except ValueError: pass
    else: raise AssertionError(value)
print('PASS media validation and byte-range unit checks')
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox']);page=b.new_page();page.set_default_timeout(5000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    html=(root/'site/index.html').read_text().replace('<script src="/app-v042.js?v=060" defer></script>','')
    page.set_content(html)
    page.evaluate("""() => {let logged=false,posts=[]; const user={id:1,username:'tester',display_name:'Tester',bio:''};window.fetch=async (url,opts={})=>{let p=url.split('?')[0],m=opts.method||'GET',status=200,r={};if(p==='/api/auth/me'){status=logged?200:401;r=logged?user:{detail:'Authentication required'}}else if(p==='/api/auth/login'){logged=true;r={expires_in:43200}}else if(p==='/api/posts'&&m==='GET'){r={items:posts,next_cursor:null}}else if(p==='/api/media/posts'&&m==='POST'){if(!(opts.body instanceof FormData)||opts.body.get('content')!=='Media caption'||opts.body.get('file').type!=='image/png')throw Error('Invalid multipart');posts=[{id:1,mine:true,display_name:'Tester',username:'tester',content:'Media caption',visibility:'public',created_at:new Date().toISOString(),reaction_count:0,comment_count:0,my_reaction:null,media_type:'image/png',byte_size:opts.body.get('file').size}];status=201;r={id:1}}else if(p==='/api/posts/1'&&m==='DELETE'){posts=[];status=204}else{status=500;r={detail:'Unexpected '+p}}return new Response(status===204?null:JSON.stringify(r),{status,headers:{'Content-Type':'application/json'}})}}""")
    page.add_script_tag(path=str(root/'site/app-v042.js'))
    page.locator('[name=username]').fill('tester');page.locator('[name=password]').fill('test-password-123');page.locator('#authForm button[type=submit]').click();page.locator('#postText').wait_for();page.locator('#postText').fill('Media caption')
    page.locator('#photo').set_input_files({'name':'photo.png','mimeType':'image/png','buffer':png});page.locator('#attachmentInfo').wait_for();page.locator('#removeMedia').click();page.locator('#attachmentInfo').wait_for(state='detached');page.locator('#photo').set_input_files({'name':'photo.png','mimeType':'image/png','buffer':png});page.locator('#publish').click();page.locator('img.post-media').wait_for();assert page.locator('img.post-media').get_attribute('src')=='/api/media/1';page.on('dialog',lambda d:d.accept());page.locator('[data-delete="1"]').click();page.locator('img.post-media').wait_for(state='detached');assert not errors,errors;b.close()
print('PASS mocked browser select, remove, multipart upload, render markup and delete')
