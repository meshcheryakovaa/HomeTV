"""Start the packaged desktop app and verify its bundled FFmpeg and web assets."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.request

from imageio_ffmpeg import get_ffmpeg_exe

root = Path(tempfile.mkdtemp())
media = root/'movies'
media.mkdir()
(root/'roots.json').write_text(json.dumps([str(media)]))
subprocess.run([get_ffmpeg_exe(),'-loglevel','error','-f','lavfi','-i','testsrc2=s=320x200:r=20',
                '-t','8','-c:v','libx264',str(media/'Sample.mp4')],check=True)
app = subprocess.Popen(['dist/HomeTV.exe'],env={**os.environ,'HOMETV_HOME':str(root)})
base = 'http://127.0.0.1:8080'
try:
    for _ in range(40):
        assert app.poll() is None
        try:
            data = json.load(urllib.request.urlopen(base+'/api', timeout=2))
            if data['media']:
                break
        except OSError:
            pass
        time.sleep(1)
    else:
        raise RuntimeError('No media after 40 seconds')
    assert data['media'][0]['title']=='Sample'
    assert b'HomeTV' in urllib.request.urlopen(base).read()
    assert b"HomeTV Lite" in urllib.request.urlopen(base+"/lite").read()
    assert urllib.request.urlopen(base+'/cover/'+data['air'][0][1]).read(2)==b'\xff\xd8'
finally:
    subprocess.run(['taskkill','/PID',str(app.pid),'/T','/F'])
