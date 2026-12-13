"""Chromium with mock REST/WebSocket, not live DB/network verification."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parent
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox'])
    page=b.new_page();page.set_default_timeout(7000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    html=(root/'site/index.html').read_text().replace('<script src="/app-v042.js?v=060" defer></script>','')
    page.set_content(html)
    page.evaluate('''() => {
      const me={id:1,username:'tester',display_name:'Tester',bio:''}, friend={id:2,username:'friend',display_name:'Friend ខ្មែរ',friendship:'friends'};
      let messages=[{id:1,sender_id:2,recipient_id:1,content:'<script>safe text</script>',created_at:'2026-12-13T00:00:00Z'}];
      const emit=(data)=>window.live?.onmessage?.({data:JSON.stringify(data)});
      class FakeSocket {static OPEN=1;constructor(){this.readyState=1;window.live=this;setTimeout(()=>{this.onopen?.();emit({active:true,typing:false,latest:messages.at(-1).id})},10)}send(v){window.sentSignal=v}close(){this.readyState=3;this.onclose?.()}}
      window.WebSocket=FakeSocket;
      window.incoming=()=>{messages.push({id:messages.at(-1).id+1,sender_id:2,recipient_id:1,content:'សួស្តី 😊',created_at:'2026-12-13T00:00:00Z'});emit({active:true,typing:true,latest:messages.at(-1).id})};
      window.fetch=async(url,opts={})=>{const [path,qs]=url.split('?'),m=opts.method||'GET';const q=new URLSearchParams(qs);let r={},status=200;
        if(path==='/api/auth/me')r=me;else if(path==='/api/posts')r={items:[],next_cursor:null};else if(path==='/api/people')r={items:[friend],next_cursor:null};else if(path==='/api/chat/2/messages'){if(m==='POST'){r={id:messages.at(-1).id+1,sender_id:1,recipient_id:2,content:JSON.parse(opts.body).content,created_at:'2026-12-13T00:00:00Z'};messages.push(r);status=201}else r={items:messages.filter(x=>!q.has('after')||x.id>Number(q.get('after'))),has_more:false}}else {status=500;r={detail:'Unexpected '+path}}return new Response(JSON.stringify(r),{status,headers:{'Content-Type':'application/json'}})};
    }''')
    page.add_script_tag(path=str(root/'site/app-v042.js'))
    page.locator('#postText').wait_for();page.locator('#sideNav [data-page=Chat]').click();page.locator('[data-chat-peer="2"]').click()
    page.locator('.chat-bubble').wait_for();assert '<script>safe text</script>' in page.locator('.chat-bubble').inner_text()
    page.get_by_text('Active in this chat').wait_for();page.locator('#chatText').fill('Hello friend');assert page.evaluate('window.sentSignal')=='typing'
    page.locator('#chatForm [type=submit]').click();page.locator('.chat-line.mine').wait_for();assert 'Hello friend' in page.locator('.chat-line.mine').inner_text()
    page.locator('#chatText').fill('Draft retained');page.evaluate('incoming()');page.get_by_text('សួស្តី 😊').wait_for();assert page.locator('#chatText').input_value()=='Draft retained';page.get_by_text('Typing…').wait_for()
    page.locator('#sideNav [data-page=Home]').click();page.locator('#postText').wait_for();assert page.evaluate('window.live.readyState')==3
    assert not errors,errors;b.close()
print('PASS mock Messenger history, escaped text, send, live receive, typing, draft preservation and socket cleanup')
