"""Loopback only. Only scripted CPU examples can be launched by POST."""
import json
import threading
import re
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from . import env as E

HERE=E.HERE/'web'
FILES={}
HOST=''
STEP=threading.Lock()
def catalog():
    from .recipes import TASKS
    pkg=E.package()
    assets=E.settings()['assets']
    recipes={t.key:t.brief()|dict(ready=(E.home()/'t2a.zip').is_file() if t.remote else t.asset in assets) for t in TASKS}
    tasks={k:E.read(pkg/'tasks'/k/'task.json') for k in [E.A,E.B]}
    return dict(app='cyberstudio-live-v1',session_config=True,recipes=recipes,dynamics='dynamics' in E.settings()['assets'],room_id=E.room_id(),titles=E.TITLES,prompts=E.PROMPTS,
                roles=E.ROLES,robot='Apollo + CyberHand',tasks=tasks,has_mj=True,
                ranges={**{k:v['frame_inclusive'] for k,v in tasks.items()},'all':[210,1380]},
                methods={'event':'关键动作加权','bc':'全程模仿'},references={'review':'复核局部候选','seed':'原始机器人参考'},
                devices={'local':'本机 CPU','server':'离线训练包'},archive=(E.home()/'archive.json').is_file(),gpu_bundle=(E.home()/'t2a.zip').is_file(),
                launcher=str(E.WORK/'cyberstudio') if (E.WORK/'cyberstudio').exists() else 'cyberstudio studio')
def setup_routes():
    E.bind()
    global HOST
    cfg=E.settings()
    HOST='127.0.0.1:'+str(cfg['port'])
    media=E.package()/'previews'
    for file,mime in [('index.html','text/html'),('lab.css','text/css'),('ui.js','text/javascript'),
                      ('archive.html','text/html'),('simulation.html','text/html'),('replay.html','text/html'),
                      ('viewer/viewer.js','text/javascript'),('viewer/three.js','text/javascript')]:
        FILES['/'+file]=(HERE/file,mime+'; charset=utf-8')
    FILES['/']=FILES['/index.html']
    FILES['/t2a.zip']=(E.home()/'t2a.zip','application/zip')
    FILES['/archive.json']=(E.home()/'archive.json','application/json; charset=utf-8')
    FILES['/replay-data.js']=(E.home()/'replay-data.js','text/javascript; charset=utf-8')
    for key,kind in [('scene.json','application/json'),('scene.bin','application/octet-stream')]:
        FILES['/viewer/'+key]=(Path(cfg['viewer'])/key,kind)
    for name in ('ego','external','flow15','Apollo_return_chair'):
        FILES[f'/111/Studio_F501/previews/{name}.mp4']=(media/(name+'.mp4'),'video/mp4')
    FILES['/media/first.mp4']=(E.package().parent/'F501/studio_audit/first_vs_seed.mp4','video/mp4')
    FILES['/media/flow15.mp4']=(media/'flow15.mp4','video/mp4')
    FILES['/media/chair.mp4']=(media/'Apollo_return_chair.mp4','video/mp4')
    return ('127.0.0.1',int(cfg['port']))

def listing():
    from itertools import islice
    return [{k:r.get(k) for k in ('id','scope','project_id','created','config','origin','status','metrics','actual_ref','elapsed')}
            for r in islice(E.records(),60)]

RUN_MATCH = re.compile(r'/api/run/([0-9]{4}-[0-9]{6}-[a-f0-9]{6})(?:/(policy[.]npz|trajectory(?:-91[1-5])?[.]json|history[.]json|replay[.]npz|poses[.]npz|handoff[.]zip|run[.]json|metrics[.]json|memory[.]json|(?:seed|reference|trial(?:[0-9]|1[0-9])|[0-9]{1,3})[.]bin))?')



def byte_range(value, size):
    """Accept a single inclusive byte range, including open and suffix forms."""
    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", value.strip(), re.ASCII | re.I)
    if not match or not any(match.groups()):
        raise ValueError
    left, right = match.groups()
    start = int(left) if left else max(0, size - int(right))
    end = min(size - 1, int(right)) if left and right else size - 1
    if start > end:
        raise ValueError
    return start, end


class Preview(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass

    def headers_for(self, status, mime, length, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.send_header("X-Frame-Options","SAMEORIGIN")
        self.send_header("Referrer-Policy","no-referrer")
        self.end_headers()

    def error_json(self, status, message):
        data = json.dumps({"error": message}, ensure_ascii=False).encode()
        self.headers_for(status, "application/json; charset=utf-8", len(data))
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if self.headers.get_all("Host") != [HOST]:
            return self.error_json(403, "请使用本机预览地址")
        url=self.path.partition("?")[0]
        if url.startswith('/api/session/'):
            from . import selection
            data=selection.read(url.removeprefix('/api/session/'))
            if data is None:
                return self.error_json(404,'找不到此终端会话。请从 CyberStudio 打开当前工作台。')
            return self.json_body(selection.public(data))
        track=re.fullmatch(r"/api/gpu-track/([0-9]{4}-[0-9]{6}-[a-f0-9]{6})/([0-9]{4}-[0-9]{6}-[a-f0-9]{6})/([0-9]{1,2})",url)
        if track:
            from .training_reference import job_track
            try:
                data=job_track(track[1],track[2],int(track[3]))
            except (OSError,KeyError,IndexError,TypeError,ValueError):
                return self.error_json(409,"该回放尚未同步或未通过核验。请在终端按作业编号取回。")
            return self.json_body(data)
        if url.startswith('/api/reference/'):
            from .training_reference import reference
            key=url.removeprefix('/api/reference/')
            if key not in ('pickup','press','release','chair'):
                return self.error_json(404,'未登记此任务')
            try:
                data=reference(key)
            except (OSError,ValueError,KeyError):
                return self.error_json(409,'训练材料缺失或校验失败，已停止预览')
            return self.json_body(data)
        if url=='/api/catalog':return self.json_body(catalog())
        if url=='/api/runs':return self.json_body(listing())
        m=RUN_MATCH.fullmatch(url)
        if m:
            f=m.group(2) or 'run.json'
            fp=E.run_path(m.group(1))/f
            if not fp.is_file() or fp.is_symlink():return self.error_json(404,'本机未找到这次实验')
            if not m.group(2):
                data=E.read(fp)
                session=data.get('host_session','')
                if re.fullmatch(r'studio-[0-9]{4}-[0-9]{6}-[0-9a-f]{6}',session):
                    if data.get('scope')=='gpu':
                        from . import selection
                        data['session_state']=(selection.read(session) or {}).get('state')
                    log=E.home()/'observations'/(session+'.jsonl')
                    if log.is_file():
                        with E.locked(log.parent):
                            data['host_observations']=[json.loads(line) for line in log.read_text().splitlines()[-160:]]
                return self.json_body(data)
            item=(fp,'application/octet-stream')
        else:item = FILES.get(url)
        if not item:
            return self.error_json(404, "没有这个预览资源")
        file, mime = item
        try:
            stream = file.open("rb")
        except OSError:
            return self.error_json(404, "预览文件不可用，请检查资源是否就绪")
        with stream:
            size = stream.seek(0, 2)
            status, start, end = 200, 0, size - 1
            extra = {} if not m or file.suffix==".bin" or file.name.startswith('trajectory') else {"Content-Disposition":f'attachment; filename="{m.group(1)}-{file.name}"'}
            if mime == "video/mp4":
                extra["Accept-Ranges"] = "bytes"
                if "Range" in self.headers:
                    try:
                        start, end = byte_range(",".join(self.headers.get_all("Range")), size)
                    except ValueError:
                        extra["Content-Range"] = f"bytes */{size}"
                        return self.headers_for(416, mime, 0, extra)
                    status = 206
                    extra["Content-Range"] = f"bytes {start}-{end}/{size}"
            remaining = end - start + 1
            self.headers_for(status, mime, remaining, extra)
            if self.command == "HEAD":
                return
            stream.seek(start)
            try:
                while remaining:
                    chunk = stream.read(min(remaining, 128 * 1024))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except (ConnectionError, TimeoutError):
                pass  # Scrubbing normally closes a previous media request.


    def json_body(self,body,status=200):
        data=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
        self.headers_for(status,'application/json; charset=utf-8',len(data))
        if self.command!='HEAD':self.wfile.write(data)


    def do_POST(self):
        if self.headers.get_all("Host")!=[HOST] or self.headers.get('Origin')!='http://'+HOST:
            return self.error_json(403,'仅限同源本机工作台')
        if self.headers.get_content_type()!='application/json':
            return self.error_json(400,'仅接收 JSON')
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=4096:raise ValueError('请求过长')
            body=json.loads(self.rfile.read(size))
            if self.path=='/api/match':
                return self.json_body(dict(task=E.match(str(body.get('text','')))))
            dynamics=self.path=='/api/dynamics'
            if dynamics:
                from .recipes import BY_ID
                if not isinstance(body,dict) or set(body)-{'iterations','mode','recipe'}:raise ValueError('参数错误')
                recipe=body.get('recipe','press')
                item=BY_ID[recipe]
                if item.remote:raise ValueError('请从终端确认远程研究任务。')
                iterations,mode=body.get('iterations',item.iterations),body.get('mode','both')
                allowed=(3,6,10) if recipe=='press' else tuple(range(1,item.iterations+1))
                if type(iterations) is not int or iterations not in allowed or mode not in item.modes:
                    raise ValueError('请选择适合此任务的轮次和控制通道')
                if item.asset not in E.settings()['assets']:raise ValueError('尚未登记该任务的动力学快照')
            elif self.path!='/api/start':return self.error_json(404,'未知操作')
            if not dynamics:
                task=body['task'];method=body['method'];epochs=body['epochs'];ref=body['ref']
                goal=body.get('prompt') or E.PROMPTS[task]
                if task not in E.TITLES or method not in ('event','bc') or type(epochs)!=int or epochs not in (40,80,120) or ref not in ('review','seed'):
                    raise ValueError('任务或参数不支持')
                if body.get('device')=='server':
                    from .handoff import prepare
                    return self.json_body(dict(id=prepare(body)),201)
                if not isinstance(goal,str) or not goal.isprintable() or len(goal)>180:raise ValueError('任务目标请使用单行短句')
        except (ValueError,KeyError,TypeError,AttributeError) as e:
            return self.error_json(400,str(e)[:100])
        if not STEP.acquire(blocking=False):return self.error_json(409,'上一个演练正在执行，请从实验记录查看。')
        import queue
        ready=queue.Queue()
        def worker():
            try:
                if dynamics:
                    from .dynamics import demo_run
                    demo_run(iterations,mode,recipe=recipe,notify=lambda *_:None,on_open=lambda info:ready.put(info['session']))
                    return
                from . import demo
                demo.run(task,method,epochs,ref,notify=lambda *_:None,goal=goal,on_open=lambda info:ready.put(info['session']))
            except Exception as exc:
                import traceback
                traceback.print_exc()
                ready.put(None)
            finally:
                STEP.release()
        threading.Thread(target=worker,daemon=True).start()
        try:rid=ready.get(timeout=15)
        except queue.Empty:rid=None
        if not rid:return self.error_json(500,'请检查项目初始化和本地服务日志')
        return self.json_body(dict(id=rid),201)

if __name__=='__main__':
    with ThreadingHTTPServer(setup_routes(), Preview) as server:
        print('CyberStudio · http://'+HOST,flush=True)
        server.serve_forever()

