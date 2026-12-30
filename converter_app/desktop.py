"""Frozen entry point: localhost-only standalone server or isolated geometry worker."""
import os,sys,json,time,socket,threading,secrets,argparse,webbrowser,ctypes
from pathlib import Path
from fastapi import Request

VERSION='0.1.13-rc.26'
WORKER_MODE=len(sys.argv)>1 and sys.argv[1]=='--geometry-worker'
WORKER_FOLDER=Path(sys.argv[3]) if WORKER_MODE and len(sys.argv)>3 else None
ORIGINAL_ARGS=list(sys.argv)


def resources():return Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[1])).resolve()


def user_data():
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Meshmelt"
    return Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'MeshToCAD'/VERSION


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


def reopen(data, no_browser):
    """Only read status. Never clear a project or stop a conversion on launch."""
    from urllib.request import urlopen
    try:
        info = json.loads((data/'desktop-runtime.json').read_text(encoding='utf8'))
        port = info['port']
        if type(port) is not int or not 0 < port < 65536:
            return False
        base = f'http://127.0.0.1:{port}'
        url = base + '/#/mesh'
        if info['url'] != url:
            return False
        with urlopen(base+'/api/desktop/status', timeout=.6) as response:
            status = json.load(response)
        if not isinstance(status, dict) or status.get('pid') != info['pid'] or not status.get('standalone'):
            return False
        if status.get('version') != VERSION:
            raise RuntimeError('Another version is using this data folder. Finish your work and choose Quit app before retrying.')
        if status.get('closing'):
            return False
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if not no_browser:
        try:
            if webbrowser.open(url):
                return True
        except Exception:
            pass
        raise RuntimeError(f'Meshmelt is running. Open {url} in your browser.')
    return True


def acquire_instance(data, no_browser, timeout=20):
    import hashlib
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    create.restype = ctypes.c_void_p
    key = hashlib.sha256(str(data).casefold().encode()).hexdigest()[:16]
    deadline = time.monotonic() + timeout
    while True:
        ctypes.set_last_error(0)
        handle = create(None, False, 'Local\\MeshToCAD_'+key)
        error = ctypes.get_last_error()
        if not handle:
            raise ctypes.WinError(error)
        if error != 183:
            return handle
        kernel.CloseHandle(ctypes.c_void_p(handle))
        if reopen(data, no_browser):
            return None
        if time.monotonic() >= deadline:
            raise RuntimeError('The Meshmelt data folder is still in use. Wait for any conversion to finish, choose Quit app in the existing window, then try again. If the app is unresponsive, save your work and restart Windows.')
        time.sleep(.2)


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
    instance = None
    if os.name == 'nt':
        instance = acquire_instance(data, args.no_browser)
        if instance is None:
            return 0
    elif reopen(data, args.no_browser):
        return 0
    from contextlib import asynccontextmanager
    from fastapi import FastAPI,HTTPException
    from fastapi.responses import HTMLResponse,JSONResponse
    from fastapi.staticfiles import StaticFiles
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    import uvicorn
    from converter_app.mesh_routes import router,jobs
    token=secrets.token_urlsafe(32);state={'server':None,'closing':False}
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
    def desktop_status():return {'ok':True,'version':VERSION,'standalone':True,'closing':state['closing'],'pid':os.getpid(),'frozen':bool(getattr(sys,'frozen',False)),'executable':sys.executable}
    @app.post('/api/desktop/new-project')
    def new_project(request:Request):
        if not secrets.compare_digest(request.headers.get('X-Mesh-To-Cad-Session',''),token):raise HTTPException(403,'Invalid local session')
        return jobs.new_project()
    @app.post('/api/desktop/quit')
    def quit_app(request:Request):
        if not secrets.compare_digest(request.headers.get('X-Mesh-To-Cad-Session',''),token):raise HTTPException(403,'Invalid local session')
        state["closing"] = True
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
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='info',loop='asyncio',http='h11',ws='none',timeout_graceful_shutdown=5,access_log=False));state['server']=server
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
        path=Path(os.environ.get('MESH_TO_CAD_DATA_DIR',user_data()))/'logs/desktop-error.log';path.parent.mkdir(parents=True,exist_ok=True);path.write_text(traceback.format_exc(),encoding='utf8')
        if os.name=='nt' and '--no-browser' not in ORIGINAL_ARGS:ctypes.windll.user32.MessageBoxW(None,f'Meshmelt could not start. Details: {path}\n\n{exc}','Meshmelt',0x10)
        raise SystemExit(1)

if __name__ == "__main__":
    run()
