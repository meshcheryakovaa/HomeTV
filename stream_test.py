from smoke import *
from playwright.sync_api import sync_playwright
for ext,codec,audio in [('avi','mpeg4','mp3'),('mkv','libx264','aac')]:
 subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=s=320x200:r=20',
                 '-f','lavfi','-i','sine','-t','16','-c:v',codec,'-c:a',audio,str(d/('sample.'+ext))],check=True)
s.scan([str(d)])
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ.get('CHROME'),args=['--no-sandbox'])
 p=b.new_page()
 p.set_default_timeout(10000)
 p.goto(base)
 p.wait_for_selector('.primary')
 for mode in ('encode','copy'):
  key=next(x['id'] for x in api()['media'] if x['mode']==mode)
  p.evaluate('id=>play(id)',key)
  p.wait_for_function('v.currentTime>0.3 && !v.paused && !current.force')
  p.evaluate('seek.value=7;seek.onchange()')
  p.wait_for_function('current.ready && position()>7.3 && !v.paused')
  with p.expect_response(lambda r:r.url.endswith("/progress/"+key)) as saved:
   p.click("#close")
  assert saved.value.ok
  p.wait_for_function('current===null')
  assert 7<=s.progress()[key]<11
  p.evaluate('id=>play(id)',key)
  p.wait_for_function('position()>7 && !v.paused && current.ready')
  p.click('#close')
  p.wait_for_function('current===null')
  print(mode,'OK')
 import time
 with s.LOCK:
  s.schedule=[[time.time()-12,key],[time.time()+4,k]]
 p.click("#tv")
 p.wait_for_selector(".primary")
 p.click(".primary")
 p.wait_for_function("current?.air && current.stream && !v.paused")
 p.wait_for_function("current?.air && !current.stream && !v.paused")
 b.close()
http.shutdown()
