import os, sys, re, json, time, random, socket, hashlib, subprocess, threading, sqlite3
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from contextlib import closing

HOME = Path(os.getenv('HOMETV_HOME') or Path.home()/'.hometv')
HOME.mkdir(parents=True, exist_ok=True)
WEB = Path(__file__).with_name('index.html')
LOCK = threading.RLock()
items, schedule = {}, []
port = 8080


def executable():
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        exe = get_ffmpeg_exe()
    except ImportError:
        exe = 'ffmpeg'
    return exe


def ff(*args):
    return subprocess.run([executable(), '-nostdin', '-hide_banner', *map(str,args)],
        stderr=subprocess.PIPE, stdout=subprocess.DEVNULL,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).stderr.decode(errors='replace')


def save(name, value):
    tmp = HOME/(name+'.tmp')
    tmp.write_text(json.dumps(value), encoding='utf8')
    tmp.replace(HOME/name)


def read(name, default):
    p = HOME/name
    return json.loads(p.read_text(encoding='utf8')) if p.exists() else default


def identify(path):
    name = re.sub(r'[._]+',' ',path.stem).strip()
    match = re.search(r'(?i)\bS(\d+)\s*E(\d+)|\b(\d+)x(\d+)\b', name)
    if not match:
        return name, ''
    s,e = [int(x) for x in match.groups() if x]
    folder = path.parent
    if re.match(r'(?i)^(season|сезон|s)\s*\d+',folder.name):
        folder = folder.parent
    return name[:match.start()].strip(' -') or folder.name, f'S{s:02}E{e:02}'


SLOTS = threading.BoundedSemaphore(3)
CHILDREN = set()


def playback(path, info):
    video = re.search(r'Video: (.+)', info)
    audio = re.search(r'Audio: (\w+)', info)
    h264 = video and video[1].startswith('h264 ') and 'yuv420p' in video[1] and 'yuv420p10' not in video[1]
    if path.suffix.lower() == '.webm':
        return 'direct'
    if not h264 or path.suffix.lower() == '.avi':
        return 'encode'
    if audio and audio[1] != 'aac':
        return 'audio'
    return 'direct' if path.suffix.lower() in ('.mp4','.m4v') else 'copy'


def stream_args(path, mode, start, encoder, lite=False):
    args = [executable(), '-nostdin','-loglevel','error','-ss',str(start),'-i',str(path),
            '-map','0:V:0','-map','0:a:0?']
    if lite:
        args += ['-vf',"scale=w='min(iw,1280)':h='min(ih,720)':force_original_aspect_ratio=decrease:force_divisible_by=2,fps=25",
                 '-c:v','libx264','-preset','veryfast','-threads','4','-pix_fmt','yuv420p',
                 '-profile:v','baseline','-level','3.1','-maxrate','2200k','-bufsize','4400k','-g','50']
    elif mode == 'encode':
        args += ['-vf','scale=trunc(iw/2)*2:trunc(ih/2)*2','-pix_fmt','yuv420p',
                 '-c:v',encoder,'-g','48','-bf','0']
        if encoder == 'libx264':
            args += ['-preset','veryfast','-tune','zerolatency','-threads','4']
        else:
            args += ['-b:v','6M']
    else:
        args += ['-c:v','copy']
    args += ['-c:a','copy'] if mode == 'copy' else ['-c:a','aac','-ac','2']
    return args + ['-movflags','+empty_moov+default_base_moof+frag_keyframe',
                   '-frag_duration','500000','-f','mp4','pipe:1']


def stop_streams():
    with LOCK:
        for proc in CHILDREN:
            if proc.poll() is None:
                proc.kill()


def scan(roots, status=print):
    global items, schedule
    known = read('index.json', {})
    found = {}
    for root in roots:
        for folder, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if not (Path(folder)/d).is_symlink()
                       and (Path(folder)/d).resolve()!=HOME]
            for name in names:
                path = Path(folder)/name
                if path.suffix.lower() not in ('.mp4','.m4v','.mkv','.avi','.mov','.webm','.ts') or path.is_symlink():
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                key = hashlib.sha256(f'{path}:{stat.st_size}:{stat.st_mtime_ns}'.encode()).hexdigest()[:24]
                if key in known and 'mode' in known[key]:
                    found[key] = known[key]
                    continue
                status('Анализ • '+name)
                info = ff('-i',path)
                m = re.search(r'Duration: (\d+):(\d+):([\d.]+)',info)
                if not m or 'Video:' not in info:
                    continue
                h,minute,sec = map(float,m.groups())
                duration = h*3600+minute*60+sec
                if duration < 1:
                    continue
                title, ep = identify(path)
                ff('-loglevel','error','-ss',duration*.24,'-i',path,'-frames:v',1,
                   '-vf','scale=960:-2','-y',HOME/(key+'.jpg'))
                found[key] = dict(id=key,title=title,ep=ep,d=duration,path=str(path),mode=playback(path,info))
    with LOCK:
        save('index.json',found)
        items = found
        schedule = read('air.json',[])
        if set(known)!=set(found):
            schedule = [row for row in schedule if row[0]<=time.time()]
        if any(k not in items for t,k in schedule):
            schedule = []
        guide()


def guide():
    global schedule
    now = time.time()
    with LOCK:
        if not items:
            return []
        start = schedule[-1][0]+items[schedule[-1][1]]['d'] if schedule else now
        if start < now:
            start, schedule = now, []
        if start < now+86400:
            movies, shows = [], {}
            for k,v in items.items():
                if v['ep']:
                    shows.setdefault(v['title'],[]).append(k)
                else:
                    movies.append(k)
            for group in shows.values():
                group.sort(key=lambda i:tuple(map(int,re.findall(r'\d+',items[i]['ep']))))
            pos = {name:0 for name in shows}
            for _,k in schedule:
                v = items[k]
                if v['ep']:
                    pos[v['title']] = shows[v['title']].index(k)+1
            bag = []
            while start < now+2*86400:
                if not bag:
                    bag = [(False,k) for k in movies]+[(True,name) for name in shows]
                    random.shuffle(bag)
                series, key = bag.pop()
                if series:
                    group = shows[key]
                    i = group[pos[key]%len(group)]
                    pos[key]+=1
                else:
                    i = key
                schedule.append([start,i])
                start += items[i]['d']
            schedule = [row for row in schedule if row[0]>=now-86400]
            save('air.json',schedule)
        return [[t,k] for t,k in schedule if t+items[k]['d']>now][:100]


def progress(key=None, seconds=0):
    with closing(sqlite3.connect(HOME/'profile.db')) as db:
        db.execute('CREATE TABLE IF NOT EXISTS progress(id TEXT PRIMARY KEY, sec REAL, updated REAL)')
        if key:
            db.execute('INSERT OR REPLACE INTO progress VALUES(?,?,?)',(key,seconds,time.time()))
            db.commit()
        return dict(db.execute('SELECT id,sec FROM progress ORDER BY updated DESC'))


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self, body, mime='application/json'):
        self.send_response(200)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        if self.command!='HEAD':
            self.wfile.write(body)

    def do_POST(self):
        k = self.path.removeprefix('/progress/')
        try:
            n = int(self.headers.get('Content-Length',0))
            if k not in items or not 0<n<=64 or self.headers.get('X-HomeTV')!='1':
                raise ValueError
            sec = float(self.rfile.read(n))
            if not 0<=sec<=items[k]['d']+10:
                raise ValueError
        except (ValueError, KeyError):
            return self.send_error(400)
        progress(k,sec)
        self.reply(b'{}')

    def stream(self, item, path):
        from urllib.parse import parse_qs
        query = parse_qs(urlsplit(self.path).query)
        try:
            start = float(query.get('start',['0'])[0])
            if not 0 <= start < item['d']:
                raise ValueError
        except ValueError:
            return self.send_error(400)
        if not SLOTS.acquire(False):
            return self.send_error(503)
        try:
            mode = item.get('mode','encode')
            # Accurate seeks can fall between keyframes.
            if start or mode == 'direct' or 'force' in query:
                mode = 'encode'
            gpu = os.getenv('HOMETV_ENCODER')
            choices = [(mode,'libx264')]
            if mode != 'encode':
                choices.append(('encode','libx264'))
            elif gpu in ('h264_nvenc','h264_qsv','h264_amf') and 'force' not in query:
                choices.insert(0,(mode,gpu))
            if 'lite' in query:
                choices = [('encode','libx264')]
            self.connection.settimeout(30)
            for method, codec in choices:
                with subprocess.Popen(stream_args(path,method,start,codec,'lite' in query),
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
                    with LOCK:
                        CHILDREN.add(proc)
                    try:
                        chunk = proc.stdout.read(32768)
                        if not chunk:
                            continue
                        self.send_response(200)
                        self.send_header('Content-Type','video/mp4')
                        self.send_header('Cache-Control','no-store')
                        self.send_header('Connection','close')
                        self.end_headers()
                        while chunk:
                            self.wfile.write(chunk)
                            chunk = proc.stdout.read(65536)
                        return
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                        with LOCK:
                            CHILDREN.discard(proc)
            self.send_error(502)
        except (ConnectionError,TimeoutError):
            pass
        finally:
            SLOTS.release()

    def lite_list(self):
        from urllib.parse import parse_qs
        args = parse_qs(urlsplit(self.path).query)
        q = args.get('q',[''])[0].casefold().strip()
        try:
            page = max(0,int(args.get('page',['0'])[0]))
        except ValueError:
            return self.send_error(400)
        with LOCK:
            times = guide()[:7]
            saved = progress()
            def row(k):
                m = items[k]
                return dict(id=k,name=(m['title']+' '+m['ep']).strip(),d=m['d'],
                            pos=saved.get(k,0),direct=(HOME/(k+'.mp4')).exists() or
                            (m.get('mode')=='direct' and Path(m['path']).suffix.lower()!='.webm'))
            result = dict(now=time.time())
            if 'cinema' in args:
                keys = [k for k,m in items.items() if q in (m['title']+' '+m['ep']).casefold()]
                keys.sort(key=lambda k:(items[k]['title'].casefold(),items[k]['ep']))
                pages = max(1,(len(keys)+9)//10)
                page = min(page,pages-1)
                result.update(page=page,pages=pages,rows=[row(k) for k in keys[page*10:page*10+10]])
            else:
                result['rows'] = [dict(row(k),start=t) for t,k in times]
        return self.reply(json.dumps(result,ensure_ascii=False).encode())

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/lite/list':
            return self.lite_list()
        if path in ('/lite','/lite/') or (self.path=='/' and 'Trident/' in self.headers.get('User-Agent','')):
            return self.reply(WEB.with_name('lite.html').read_bytes(),'text/html; charset=utf-8')
        if path=='/':
            return self.reply(WEB.read_bytes(),'text/html; charset=utf-8')
        if path=='/api':
            with LOCK:
                data = dict(media=[{k:v for k,v in m.items() if k!='path'} | ({'mode':'direct'} if (HOME/(m['id']+'.mp4')).exists() else {}) for m in items.values()],
                            air=guide(),now=time.time(),progress=progress())
            return self.reply(json.dumps(data).encode())
        match = re.fullmatch('/(video|cover|stream)/([a-f0-9]{24})',path)
        if not match or match[2] not in items:
            return self.send_error(404)
        key = match[2]
        if match[1]=='cover':
            cover = HOME/(key+'.jpg')
            return self.reply(cover.read_bytes(),'image/jpeg') if cover.exists() else self.send_error(404)
        p = HOME/(key+'.mp4')
        if match[1]=='stream':
            item = items[key]
            return self.stream(item,Path(item['path']))
        if not p.exists():
            p = Path(items[key]['path'])
        try:
            stream = p.open('rb')
        except OSError:
            return self.send_error(404)
        with stream:
            size = os.fstat(stream.fileno()).st_size
            a,b = 0,size-1
            r = self.headers.get('Range')
            if r:
                m = re.fullmatch(r'bytes=(\d*)-(\d*)',r)
                if not m or not any(m.groups()):
                    a = size
                elif not m[1]:
                    a = max(0,size-int(m[2]))
                else:
                    a = int(m[1])
                    if m[2]:
                        b = min(b,int(m[2]))
                if a>b:
                    self.send_response(416)
                    self.send_header('Content-Range',f'bytes */{size}')
                    self.end_headers()
                    return
            self.send_response(206 if r else 200)
            if r:
                self.send_header('Content-Range',f'bytes {a}-{b}/{size}')
            self.send_header('Content-Type','video/webm' if p.suffix.lower()=='.webm' else 'video/mp4')
            self.send_header('Accept-Ranges','bytes')
            left = b-a+1
            self.send_header('Content-Length',str(left))
            self.end_headers()
            stream.seek(a)
            try:
                while left:
                    buf = stream.read(min(left,262144))
                    if not buf:
                        break
                    self.wfile.write(buf)
                    left -= len(buf)
            except ConnectionError:
                pass

    do_HEAD = do_GET


def desktop():
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import webbrowser
    app = tk.Tk()
    app.title('HomeTV • Сервер')
    app.geometry('700x610')
    app.configure(bg='#151517')
    app.option_add('*Font','{Segoe UI} 11')
    roots = read('roots.json',[])
    http = None
    busy = False

    def label(value,size=11,color='white'):
        w = tk.Label(app,text=value,bg='#151517',fg=color,font=('Segoe UI',size,'bold'),anchor='w')
        w.pack(fill='x',padx=24,pady=6)
        return w

    def button(row,text,cmd):
        tk.Button(row,text=text,command=cmd,bg='#343438',fg='white',relief='flat',
                  padx=10,pady=5,cursor='hand2').pack(side='left',padx=3)

    def bar():
        frame = tk.Frame(app,bg='#151517')
        frame.pack(fill='x',padx=21,pady=8)
        return frame

    def toggle():
        nonlocal http
        if http:
            http.shutdown()
            stop_streams()
            http.server_close()
            http = None
            address.config(text='Сервер остановлен')
            return
        try:
            http = ThreadingHTTPServer(('',port),Handler)
        except OSError as exc:
            messagebox.showerror('Порт 8080 недоступен',str(exc))
            return
        threading.Thread(target=http.serve_forever,daemon=True).start()
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
        address.config(text='   '.join(f'http://{i}:{port}' for i in ips if not i.startswith('127.')) or 'http://localhost:8080')

    def report(msg):
        app.after(0,lambda: state.config(text=msg))

    def work(convert=False):
        nonlocal busy
        if busy:
            return
        busy = True
        def run():
            nonlocal busy
            try:
                scan(roots.copy(),report)
                if convert:
                    for k,v in items.items():
                        dst = HOME/(k+'.mp4')
                        if dst.exists():
                            continue
                        report('Кодирование • '+v['title'])
                        tmp = HOME/(k+'.part.mp4')
                        err = ff('-loglevel','error','-y','-i',v['path'],'-map','0:v:0','-map','0:a:0?',
                                 '-vf','scale=trunc(iw/2)*2:trunc(ih/2)*2','-c:v','libx264','-preset','veryfast',
                                 '-pix_fmt','yuv420p','-c:a','aac','-ac','2','-movflags','+faststart',tmp)
                        if err or not tmp.exists() or not tmp.stat().st_size:
                            raise RuntimeError('Ошибка конвертации '+v['title']+' '+err[:90])
                        tmp.replace(dst)
                report(f'Видео в медиатеке: {len(items)}')
            except Exception as exc:
                report(str(exc))
            finally:
                busy = False
        threading.Thread(target=run,daemon=True).start()

    def change(add):
        if busy:
            return messagebox.showinfo('HomeTV','Дождитесь завершения обработки')
        if add:
            root = filedialog.askdirectory()
            if not root or root in roots:
                return
            roots.append(root)
        elif folders.curselection():
            roots.pop(folders.curselection()[0])
        folders.delete(0,'end')
        folders.insert('end',*roots)
        save('roots.json',roots)
        work()

    label('HomeTV',26,'#ff7628')
    label('Адрес для устройств в домашней сети',10,'#aaaab0')
    address = label('',13)
    address.config(wraplength=620)
    row = bar()
    button(row,'Запуск / остановка',toggle)
    button(row,'Открыть в браузере',lambda:webbrowser.open('http://localhost:8080'))
    label('Папки с видео')
    folders = tk.Listbox(app,height=5,bg='#232326',fg='white',bd=0,highlightthickness=0)
    folders.pack(fill='x',padx=24)
    folders.insert('end',*roots)
    row = bar()
    button(row,'+ Папка',lambda:change(True))
    button(row,'Убрать',lambda:change(False))
    button(row,'Обновить',work)
    button(row,'Подготовить MP4',lambda: work(True) if messagebox.askyesno('HomeTV',
        'Создать MP4-копии всей медиатеки в '+str(HOME)+'? Потребуется дополнительное место.') else None)
    state = label('Запуск…',11,'#ff9850')
    state.config(wraplength=610)
    label('Доступ без пароля. Используйте только в доверенной сети.',10,'#aaaab0')
    toggle()
    work()
    try:
        app.mainloop()
    finally:
        stop_streams()


if __name__=='__main__':
    desktop()
