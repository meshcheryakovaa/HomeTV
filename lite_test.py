from smoke import *
from playwright.sync_api import sync_playwright
assert b'HomeTV Lite' in get('/',headers={'User-Agent':'Trident/7.0; rv:11.0'}).read()
assert b'HomeTV Lite' not in get('/').read()
assert len(json.load(get('/lite/list'))['rows'])==7
subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=s=320x200:r=20',
                '-t','12','-c:v','mpeg4',str(d/'Surface.avi')],check=True)
s.scan([str(d)])
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ.get('CHROME'),args=['--no-sandbox'])
 p=b.new_page(viewport=dict(width=1366,height=768),has_touch=True)
 errors=[]
 p.on('pageerror',lambda e: errors.append(str(e)))
 p.set_default_timeout(12000)
 p.goto(base+'/lite')
 p.tap('#live')
 playing="document.querySelector('video').currentTime>0.3 && !document.querySelector('video').paused"
 p.wait_for_function(playing)
 p.tap('#back')
 p.tap('#films')
 p.fill('#q','Surface')
 p.tap('#search button')
 p.wait_for_selector('.row:has-text("Surface")')
 p.tap('.row:has-text("Surface")')
 p.wait_for_function(playing)
 assert '/stream/' in p.locator('video').evaluate('v=>v.src')
 with p.expect_response(lambda r:'/progress/' in r.url) as saved:
  p.tap('#back')
 assert saved.value.ok
 assert not errors,errors
 b.close()
http.shutdown()
