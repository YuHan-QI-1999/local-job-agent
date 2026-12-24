from ui_server import serve
from playwright.sync_api import expect
from app.api.routes.jobs import list_job_posts
from app.db.session import get_connection
from app.core.paths import DB_PATH
from app.jobs import verification
from app.jobs.application_links import Check
from pathlib import Path
import json
from app.mcp_server import recommend_jobs
assert DB_PATH.parent.name=='goal-replay'
ids=[j.id for j in list_job_posts(limit=5,offset=0,target_id='three',application_status='login_required').items]
with get_connection() as db:
 db.executemany("UPDATE job_posts SET application_status='unchecked', verified_at=NULL WHERE id=?",[(x,) for x in ids])
attempt=[]
async def fake(job):
 attempt.append(job.id)
 if len(attempt)==2:
  return Check("unavailable","模拟加载失败")
 return Check("login_required","需登录后继续",job.source_url)
verification.verify=fake
out=Path('reports/goal')
with serve() as (p,url):
 req=[]
 p.on('request',lambda r:req.append(r.url) if r.url.endswith('/api/resumes') else None)
 p.goto(url+'/#search')
 tab=lambda g:p.locator('[data-group="'+g+'"]')
 cards=p.locator('[data-job-id]')
 expect(tab('pending')).to_contain_text('5')
 tab('pending').click()
 expect(cards).to_have_count(5)
 req.clear()
 p.get_by_text('验证前 5 个未检查入口').click()
 retry=p.get_by_text('仅重试失败的 1 条')
 retry.wait_for(timeout=21000)
 expect(cards).to_have_count(1)
 print('batch',len(attempt),len(req),flush=True)
 assert len(attempt)==5 and len(req)==1
 p.screenshot(path=str(out/'batch-retry.png'))
 retry.click()
 expect(tab('pending')).to_contain_text('0')
 assert len(attempt)==6 and attempt[-1]==attempt[1]
 tab('login_required').click()
 expect(cards).to_have_count(30)
 p.locator('select[aria-label=个人确认]').first.select_option('applied')
 expect(p.get_by_text('本人记录于',exact=False).first).to_be_visible()
 assert cards.first.locator('[data-status=login_required]').count()==1
 assert not p.get_by_text('打开申请入口',exact=False).count()
 p.screenshot(path=str(out/'login-list.png'))
 result={}
 for g in ['login_required','stale','pending','invalid','verified']:
  tab('inbox' if g=='verified' else g).click()
  expected=[]; shown=[];mc=[]
  count=recommend_jobs('three')['status_counts'][g]
  for k in range(0,count,30):
   rows=list_job_posts(target_id='three',application_status=g,offset=k,limit=30).items
   if k:p.get_by_role('button',name='下一页').click()
   expect(cards).to_have_count(len(rows))
   expect(cards.first).to_have_attribute('data-job-id',rows[0].id)
   expected.extend(j.id for j in rows)
   shown.extend(cards.evaluate_all("els=>els.map(e=>e.dataset.jobId)"))
  for k in range(0,count,20):
   mc.extend(j["id"] for j in recommend_jobs('three',status=g,limit=20,offset=k)['items'])
  if not count:expect(cards).to_have_count(0)
  assert mc==expected==shown and count==len(set(shown)),(g,len(mc),len(shown))
  result[g]=shown
 print('matched', {k:len(v) for k,v in result.items()})
 (out/'status-groups.json').write_text(json.dumps(dict(group_ids=result,checks=attempt),indent=2))
