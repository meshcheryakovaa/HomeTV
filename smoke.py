import os,tempfile,threading,subprocess
from pathlib import Path
d=Path(tempfile.mkdtemp())
os.environ['HOMETV_HOME']=str(d/'cache')
import server as s
for name in ['Фильм','Кухня S01E02','Кухня S01E01']:
 subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=s=320x200:r=20','-t','32','-c:v','libx264',str(d/(name+'.mp4'))],check=True)
s.scan([str(d)])
http=s.ThreadingHTTPServer(('127.0.0.1',0),s.Handler)
threading.Thread(target=http.serve_forever,daemon=True).start()
import urllib.request as u,json
base='http://127.0.0.1:'+str(http.server_port)
def get(path,**kw):
 return u.urlopen(u.Request(base+path,**kw))
def api():
 return json.load(get('/api'))
a=api()
assert len(a['media'])==3 and a['air'][0]==api()['air'][0]
k=a['air'][0][1]
assert get('/cover/'+k).read(2)==b'\xff\xd8'
r=get('/video/'+k,headers={'Range':'bytes=20-99'})
assert r.status==206 and len(r.read())==80
get('/progress/'+k,data=b'12.5',headers={'X-HomeTV':'1'})
assert api()['progress'][k]==12.5
assert b'HomeTV' in get('/').read()
if __name__=='__main__': http.shutdown()
print('OK')
