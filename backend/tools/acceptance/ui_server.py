from contextlib import contextmanager
from pathlib import Path
import socket,threading,time
from playwright.sync_api import sync_playwright
from fastapi.staticfiles import StaticFiles
import uvicorn
from app.core.paths import DB_PATH
from app.connectors.industry_portal import browser_options
from app.main import app
assert Path('.checks').resolve() in DB_PATH.resolve().parents
app.mount('/',StaticFiles(directory='.checks/webdist',html=True))
@contextmanager
def serve():
 with socket.socket() as sk:
  sk.bind(('127.0.0.1',0))
  server=uvicorn.Server(uvicorn.Config(app,log_level='error',access_log=False))
  t=threading.Thread(target=server.run,kwargs={'sockets':[sk]},daemon=True)
  t.start()
  for _ in range(100):
   if server.started:break
   time.sleep(.05)
  assert server.started
  try:
   with sync_playwright() as w:
    b=w.chromium.launch(**browser_options())
    p=b.new_page(viewport={'width':1366,'height':870},locale='zh-CN',service_workers='block')
    p.set_default_timeout(7500)
    url='http://127.0.0.1:'+str(sk.getsockname()[1])
    p.route('**/*',lambda route:route.continue_() if route.request.url.startswith(url+'/') else route.abort())
    p.on('pageerror',lambda e:print('ERROR',str(e)))
    p.on('response',lambda r:print('BAD',r.status,r.url) if r.status>=400 else None)
    try:yield p,url
    finally:b.close()
  finally:
   server.should_exit=True
   t.join(5)
