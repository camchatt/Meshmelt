"""Frozen entry point: localhost-only standalone server or isolated geometry worker."""
import os,sys,json,time,socket,threading,secrets,argparse,webbrowser,ctypes
from pathlib import Path
from fastapi import Request

VERSION='0.1.13-rc.22'
WORKER_MODE=len(sys.argv)>1 and sys.argv[1]=='--geometry-worker'
WORKER_FOLDER=Path(sys.argv[3]) if WORKER_MODE and len(sys.argv)>3 else None
ORIGINAL_ARGS=list(sys.argv)


def resources():return Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[1])).resolve()


def user_data():
    return Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'MeshToCAD'


def redirect_missing_streams(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    if sys.stdout is None:sys.stdout=path.open('a',encoding='utf8',buffering=1)
    if sys.stderr is None:sys.stderr=sys.stdout


def local_write_origin_allowed(origin,host,fetch_site=None):
    from urllib.parse import urlsplit
    try:
        expected=urlsplit('http://'+host)
        if expected.hostname not in ('127.0.0.1','localhost'):return False
        if fetch_site not in (None,'none','same-origin'):return False
        if origin is None:return True  # Native localhost clients have no Origin.
        supplied=urlsplit(origin)
        return (supplied.scheme=='http' and supplied.hostname==expected.hostname
                and (supplied.port or 80)==(expected.port or 80)
                and not supplied.path and not supplied.query and not supplied.fragment
                and supplied.username is None)
    except (ValueError,TypeError):return False


def reset_existing_instance(data, no_browser=False):
    """Reuse this version with a fresh project; gracefully retire an older app."""
    from urllib.request import urlopen, Request as UrlRequest
    from urllib.error import HTTPError
    from urllib.parse import urlsplit
    import re
    runtime=data/'desktop-runtime.json'
    if not runtime.is_file():return False
    try:
        info=json.loads(runtime.read_text(encoding='utf8'))
        parsed=urlsplit(info['url'])
        if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost') or parsed.username or parsed.port!=info['port']:return False
        base=f'http://127.0.0.1:{parsed.port}'
        def read(path):
            with urlopen(base+path,timeout=3) as response:return response.read().decode('utf8')
        status=json.loads(read('/api/desktop/status'))
        if status.get('pid')!=info['pid']:return False
        html=read('/')
        match=re.search(r'window\.meshToCadSession=("[^"\r\n]+")',html)
        if not match:raise RuntimeError('Running app cannot be reset securely. Quit it before reopening Meshmelt.')
        token=json.loads(match.group(1))
        same=status.get('version')==VERSION
        action='/api/desktop/new-project' if same else '/api/desktop/quit'
        request=UrlRequest(base+action,data=b'',method='POST',headers={'X-Mesh-To-Cad-Session':token})
        with urlopen(request,timeout=15):pass
        if same:
            if not no_browser:webbrowser.open(info['url'])
            return True
        for _ in range(100):
            try:read('/api/desktop/status')
            except OSError:return False
            time.sleep(.1)
        raise RuntimeError('The older Meshmelt app is still closing. Retry after it stops.')
    except HTTPError as exc:raise RuntimeError("The running Meshmelt app could not be reset. Quit it and reopen the executable.") from exc
    except (OSError,ValueError,KeyError):return False


def main():
    # This path is the worker executable's internal protocol, never an HTTP path.
    if len(sys.argv)>1 and sys.argv[1]=='--geometry-worker':
        folder=Path(sys.argv[3]);redirect_missing_streams(folder/'worker.log')
        sys.argv=[sys.argv[0],*sys.argv[2:]]
        from recovery.browser_worker import main as worker
        return worker()
    parser=argparse.ArgumentParser(description='Meshmelt local mesh-to-CAD workbench')
    parser.add_argument('--no-browser',action='store_true');parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--data-dir',type=Path);args=parser.parse_args()
    data=(args.data_dir or user_data()).resolve();data.mkdir(parents=True,exist_ok=True)
    redirect_missing_streams(data/'logs/desktop.log')
    os.environ['MESH_TO_CAD_RESOURCE_ROOT']=str(resources())
    os.environ['MESH_TO_CAD_DATA_DIR']=str(data)
    os.environ['MESH_TO_CAD_STANDALONE']='1'
    if reset_existing_instance(data,args.no_browser):return 0
    instance=None
    if os.name=='nt':
        import hashlib
        kernel=ctypes.WinDLL('kernel32',use_last_error=True);kernel.CreateMutexW.restype=ctypes.c_void_p
        key=hashlib.sha256(str(data).casefold().encode()).hexdigest()[:16]
        instance=kernel.CreateMutexW(None,False,'Local\\MeshToCAD_'+key)
        if ctypes.get_last_error()==183:
            kernel.CloseHandle(ctypes.c_void_p(instance))
            for _ in range(50):
                if reset_existing_instance(data,args.no_browser):return 0
                time.sleep(.1)
            raise RuntimeError('Another Meshmelt instance is starting. Retry shortly.')
    from contextlib import asynccontextmanager
    from fastapi import FastAPI,HTTPException
    from fastapi.responses import HTMLResponse,JSONResponse
    from fastapi.staticfiles import StaticFiles
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    import uvicorn
    from converter_app.mesh_routes import router,jobs
    token=secrets.token_urlsafe(32);state={'server':None}
    @asynccontextmanager
    async def lifespan(app):
        yield
        jobs.close()
    app=FastAPI(title='Meshmelt',version=VERSION,lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost'])
    app.include_router(router,prefix='/api')
    @app.middleware('http')
    async def local_writes(request:Request,call_next):
        if request.method in ('POST','PUT','PATCH','DELETE') and not local_write_origin_allowed(request.headers.get('origin'),request.headers.get('host',''),request.headers.get('sec-fetch-site')):
            return JSONResponse({'detail':'State changes require this local app origin'},status_code=403)
        return await call_next(request)
    @app.get('/api/desktop/status')
    def desktop_status():return {'ok':True,'version':VERSION,'standalone':True,'pid':os.getpid(),'frozen':bool(getattr(sys,'frozen',False)),'executable':sys.executable}
    @app.post('/api/desktop/new-project')
    def new_project(request:Request):
        if not secrets.compare_digest(request.headers.get('X-Mesh-To-Cad-Session',''),token):raise HTTPException(403,'Invalid local session')
        return jobs.new_project()
    @app.post('/api/desktop/quit')
    def quit_app(request:Request):
        if not secrets.compare_digest(request.headers.get('X-Mesh-To-Cad-Session',''),token):raise HTTPException(403,'Invalid local session')
        def stop():time.sleep(.3);state['server'].should_exit=True
        threading.Thread(target=stop,daemon=True).start()
        return {'stopping':True}
    ui = resources() / ('web' if getattr(sys, 'frozen', False) else 'frontend/dist')
    @app.get('/',response_class=HTMLResponse)
    def index():
        html=(ui/'index.html').read_text(encoding='utf8')
        return html.replace('<head>','<head><script>window.meshToCadStandalone=true;window.meshToCadSession='+json.dumps(token)+';</script>',1)
    app.mount('/assets',StaticFiles(directory=ui/'assets'),name='assets')
    sock=socket.socket();sock.bind(('127.0.0.1',args.port));sock.listen(128)
    port=sock.getsockname()[1];url=f'http://127.0.0.1:{port}/#/mesh'
    runtime={'pid':os.getpid(),'url':url,'port':port,'version':VERSION,'data_dir':str(data)}
    (data/'desktop-runtime.json').write_text(json.dumps(runtime,indent=2),encoding='utf8')
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='info',loop='asyncio',http='h11',ws='none',access_log=False));state['server']=server
    if not args.no_browser:
        def open_ui():
            problem = 'Meshmelt did not start listening in time.'
            for _ in range(100):
                if server.started:
                    try:
                        if webbrowser.open(url):
                            return
                        problem = 'Windows could not open the default browser.'
                    except Exception as exc:
                        problem = f'Browser launch failed: {exc}'
                    break
                time.sleep(.1)
            log = data / 'logs' / 'desktop.log'
            with log.open('a', encoding='utf-8') as stream:
                stream.write(f'{problem}\nLocal address: {url}\n')
            if os.name == 'nt':
                ctypes.windll.user32.MessageBoxW(
                    None, f'{problem}\n\nLocal address: {url}\nLog: {log}',
                    'Meshmelt', 0x10
                )
        threading.Thread(target=open_ui,daemon=True).start()
    try:server.run(sockets=[sock])
    finally:
        (data/'desktop-runtime.json').unlink(missing_ok=True)
        if instance:ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(instance))
    return 0

def run():
    try:raise SystemExit(main())
    except Exception as exc:
        import traceback
        if WORKER_MODE and WORKER_FOLDER:
            with (WORKER_FOLDER/'worker.log').open('a',encoding='utf8') as log:log.write(traceback.format_exc())
            raise SystemExit(1)  # No modal/bootloader GUI for a background worker failure.
        path=user_data()/'logs/desktop-error.log';path.parent.mkdir(parents=True,exist_ok=True);path.write_text(traceback.format_exc(),encoding='utf8')
        if os.name=='nt' and '--no-browser' not in ORIGINAL_ARGS:ctypes.windll.user32.MessageBoxW(None,f'Meshmelt could not start. Details: {path}\n\n{exc}','Meshmelt',0x10)
        raise SystemExit(1)
