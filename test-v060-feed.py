"""Mock browser regression: post reactions and comment composer, desktop and mobile."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import os
root=Path(__file__).resolve().parent
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox'])
 for mobile in [False,True]:
  page=b.new_page(viewport={'width':390 if mobile else 1200,'height':850},has_touch=mobile,is_mobile=mobile);page.set_default_timeout(6000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
  page.set_content((root/'site/index.html').read_text().replace('<script src="/app-v042.js?v=060" defer></script>',''))
  page.evaluate('''() => {const now=new Date().toISOString(), me={id:1,username:'tester',display_name:'Tester',bio:''},post={id:2,mine:true,display_name:'Tester',username:'tester',created_at:now,content:'Sample post',visibility:'public',reaction_count:2,reaction_icons:['❤️','😂'],my_reaction:null,comment_count:1};let comments=[{id:1,display_name:'Friend',content:'<img src=x onerror=alert(1)>',created_at:now,mine:false}];window.fetch=async(url,opts={})=>{let path=url.split('?')[0],m=opts.method||'GET',status=200,r={};if(path==='/api/auth/me')r=me;else if(path==='/api/posts')r={items:[post],next_cursor:null};else if(path==='/api/posts/2/reaction'){const emoji=JSON.parse(opts.body).emoji;post.my_reaction=emoji;post.reaction_count=2+Number(!!emoji);post.reaction_icons=emoji?[emoji,'❤️','😂']:['❤️','😂'];r={my_reaction:emoji,reaction_count:post.reaction_count,reaction_icons:post.reaction_icons}}else if(path==='/api/posts/2/comments'){if(m==='POST'){comments.unshift({id:2,display_name:'Tester',content:JSON.parse(opts.body).content,created_at:now,mine:true});status=201;r=comments[0]}else r={items:comments,next_cursor:null}}else {status=500;r={detail:path}}return new Response(JSON.stringify(r),{status,headers:{'Content-Type':'application/json'}})}}''')
  page.add_script_tag(path=str(root/'site/app-v042.js'));page.locator('[data-toggle-like]').wait_for();assert page.locator('.reaction-dot').count()==2
  page.locator('[data-toggle-like]').click();page.locator('[data-toggle-like][aria-pressed=true]').wait_for();assert '3' in page.locator('.reaction-summary').inner_text()
  page.locator('[data-comments]').last.click();page.locator('.comment-row').wait_for();assert '<img src=x onerror=alert(1)>' in page.locator('.comment-row').inner_text();assert not page.locator('.comment-row img').count()
  page.locator('.comment-form input').fill('សួស្តី 😊');page.locator('[data-reaction-menu]').click();page.locator('[data-glyph="😮"]').click();page.get_by_text('Wow',exact=False).first.wait_for();assert page.locator('.comment-form input').input_value()=='សួស្តី 😊'
  page.locator('.comment-form [type=submit]').click();page.locator('.comment-row').get_by_text('សួស្តី 😊').wait_for();assert '2' in page.locator('.feed-stats button').inner_text()
  page.locator('[data-toggle-like]').click();page.locator('[data-toggle-like][aria-pressed=false]').wait_for();assert not errors,errors;page.close()
 b.close()
print('PASS desktop/mobile reaction summary, toggle, picker, preserved comment draft, comment submit and escaped text')
