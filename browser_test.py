from smoke import *
get("/progress/"+k,data=b"0",headers={"X-HomeTV":"1"})
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ.get('CHROME'),args=['--no-sandbox'])
 def page():
  p=b.new_page(viewport=dict(width=390,height=844))
  p.on('pageerror',lambda e: print('ERROR',e))
  p.set_default_timeout(4000)
  p.goto('http://127.0.0.1:'+str(http.server_port))
  p.wait_for_selector('.primary')
  return p
 p=page()
 p.click('.primary')
 p.wait_for_function('v.currentTime>0 && !v.paused')
 p.click('#close')
 p.click('#cinema')
 p.click('.card')
 p.wait_for_function('!v.paused')
 p.evaluate('v.currentTime=12')
 p.wait_for_timeout(500)
 p.click('#close')
 p.wait_for_timeout(500)
 assert 11 < next(iter(s.progress().values())) < 16
 p=page()
 p.click('#cinema')
 p.click('.card')
 p.wait_for_function('v.currentTime>11 && !v.paused')
 print('OK',p.evaluate('v.currentTime'),p.evaluate('document.body.scrollWidth'))
