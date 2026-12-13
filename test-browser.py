from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
import threading
from playwright.sync_api import sync_playwright
root=Path(__file__).parent/'site'
http=ThreadingHTTPServer(('127.0.0.1',0),partial(SimpleHTTPRequestHandler,directory=str(root)))
threading.Thread(target=http.serve_forever,daemon=True).start()
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
    context=browser.new_context(viewport={'width':390,'height':844},accept_downloads=True)
    page=context.new_page(); errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(f'http://127.0.0.1:{http.server_port}/index.html',wait_until='domcontentloaded',timeout=10000)
    page.locator('#postText').fill('Mithly test')
    page.locator('[data-emoji="post"]').click();page.locator('#emojiSearch').fill('cambodia');page.locator('.emoji-cell').first.click();page.locator('#emojiDone').click()
    assert '🇰🇭' in page.locator('#postText').input_value()
    page.locator('#mood').select_option('😊');page.locator('#postLocation').select_option('Phnom Penh');page.locator('#publish').click();post=page.locator('article').first
    assert 'Mithly test' in post.inner_text();post.locator('[data-quick][data-glyph="❤️"]').click();assert post.locator('[data-quick][data-glyph="❤️"]').get_attribute('aria-pressed')=='true'
    post.locator('input').fill('Comment test');post.locator('form button[type="submit"]').click();assert 'Comment test' in page.locator('article').first.inner_text()
    page.locator('#mobileNav [data-page="Explore"]').click();page.locator('[data-follow]').first.click();page.locator('#mobileNav [data-page="Home"]').click();page.locator('[data-feed="Following"]').click();assert page.locator('article').count()==2
    page.locator('#mobileNav [data-page="Profile"]').click();page.locator('#main [data-page="Settings"]').click();page.locator('#lang').select_option('km');assert page.locator('html').get_attribute('lang')=='km';page.locator('[data-setting="dark"]').check();assert 'dark' in page.locator('body').get_attribute('class');page.locator('#lang').select_option('en');page.locator('[data-setting="dark"]').uncheck()
    page.locator('#mobileNav [data-page="Chat"]').click();page.locator('#chatForm input').fill('Hello');page.locator('#chatForm button.primary').click();assert 'Hello' in page.locator('.chatbubble').inner_text()
    page.reload();assert page.locator('article').first.inner_text().find('Mithly test')>=0
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.screenshot(path=str(root.parent/'mobile-preview.png'),full_page=False)
    page.set_viewport_size({'width':1280,'height':900});page.screenshot(path=str(root.parent/'desktop-preview.png'),full_page=False)
    assert not errors,errors
    browser.close();print('PASS: browser post, emoji search/insertion, mood, reaction, comment, follow feed, language, theme, chat, persistence, mobile width')
http.shutdown()
