import asyncio,logging,re,time
from app.config import settings
from app.services.ytdlp import fetch_info,download_section
from app.services.ffmpeg import render,render_remote
from .jobs import Job,JobStore
from .timeparse import resolve_range
from .errors import FetchError
class Pipeline:
    def __init__(self):
        self.store=JobStore()
        self.submit_lock=asyncio.Lock()
        self.info_cache={}
        self.fetch_sem=asyncio.Semaphore(settings.fetch_workers)
        self.clip_q=asyncio.Queue()
        self.render_q=asyncio.Queue()
        self.tasks=[]
    async def info(self,url):
        cached=self.info_cache.get(url)
        if cached and time.monotonic()-cached[0]<600:return cached[1]
        async def fetch():
            async with self.fetch_sem:
                result=await fetch_info(url)
                if len(self.info_cache)>=100:self.info_cache.pop(next(iter(self.info_cache)))
                self.info_cache[url]=(time.monotonic(),result)
                return result
        try: return await asyncio.wait_for(fetch(),75)
        except asyncio.TimeoutError: raise FetchError("Video lookup timed out. Please retry.")
    async def submit(self,req,kind):
        info=await self.info(req.url)
        s,e=resolve_range(req.start,req.duration,req.end,info.duration,settings.max_clip_seconds)
        async with self.submit_lock:
            for existing in self.store.jobs.values():
                if existing.kind==kind and existing.req==req and existing.start==s and existing.end==e and existing.state in ("QUEUED","CLIPPING","RENDERING") and not existing.cancelled:return existing
            j=Job(req,kind,s,e,info.title)
            await self.store.add(j)
            await self.render_q.put(j)
            return j
    def start(self):
        self.store.restore()
        self.tasks=[asyncio.create_task(self.worker(self.clip_q,'CLIPPING')) for _ in range(min(1,settings.clip_workers))]+[asyncio.create_task(self.worker(self.render_q,'RENDERING')) for _ in range(min(1,settings.render_workers))]
    async def stop(self):
        for t in self.tasks:t.cancel()
        await asyncio.gather(*self.tasks,return_exceptions=True)
    def cleanup(self,j,keep_source=False):
        if not keep_source:
            for p in settings.tmp_dir.glob(j.id+'.*'):p.unlink(missing_ok=True)
        if j.state!='DONE':
            (settings.tmp_dir/f'preview_{j.id}.mp4').unlink(missing_ok=True)
            if j.output_path:j.output_path.unlink(missing_ok=True)
    async def worker(self,q,stage):
        while True:
            j=await q.get()
            try:
                if j.cancelled:continue
                j.state=j.stage=stage
                j.updated_at=time.time()
                j.message=stage.title()
                logging.info('%s %s',j.id,stage)
                if stage=='CLIPPING':
                    j.source=await download_section(j)
                    if not j.cancelled:await self.render_q.put(j)
                else:
                    if j.kind=='preview':dst=settings.tmp_dir/f'preview_{j.id}.mp4'
                    else:
                        name=re.sub(r'[^\w .-]','_',j.title)[:80].strip(' .') or 'clip'
                        stem=f'{name}_{j.start:g}-{j.end:g}_{j.req.aspect.replace(":","x")}'
                        custom=re.sub(r'[^\w .-]','_',j.req.clip_name).strip(' .')[:80].removesuffix('.mp4').strip(' .')
                        if custom and custom.split('.')[0].upper() in ('CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))):custom='clip_'+custom
                        dst=settings.download_dir/f'{custom or stem}.mp4'
                        if not custom or dst.exists():dst=settings.download_dir/f'{custom or stem}_{j.id[:8]}.mp4'
                    j.output_path=dst
                    await render_remote(j,dst)
                    if not j.cancelled:
                        j.state='DONE';j.progress=100;j.message='Ready'
                        self.cleanup(j)
            except asyncio.CancelledError:
                j.state='CANCELLED';self.cleanup(j);raise
            except Exception as exc:
                logging.exception('Job %s failed',j.id)
                j.state='CANCELLED' if j.cancelled else 'FAILED'
                j.message='Cancelled' if j.cancelled else f'{stage.title()} failed; see logs'
                if not j.cancelled:
                    if 'resolve hostname' in str(exc).lower():j.message='Media server DNS failure. Retry on a stable connection.'
                    elif isinstance(exc,asyncio.TimeoutError):j.message='Processing timed out. Retry or select a shorter clip.'
                self.cleanup(j,keep_source=stage=='RENDERING' and not j.cancelled)
            finally:
                if j.cancelled:
                    j.state='CANCELLED';self.cleanup(j)
                j.updated_at=time.time();self.store.save();q.task_done()
    async def cancel(self,j):
        if j.state in ('DONE','FAILED','CANCELLED'):return
        j.cancelled=True
        p=j.current_proc
        if p and p.returncode is None:
            p.terminate()
            try:await asyncio.wait_for(p.wait(),5)
            except asyncio.TimeoutError:p.kill();await p.wait()
        j.state='CANCELLED';j.message='Cancelled';self.store.save()
    async def retry(self,j):
        if j.state!='FAILED' or j.attempts>=3:raise ValueError('Retry unavailable')
        j.attempts+=1;j.cancelled=False;j.state='QUEUED';j.message='Retry queued';self.store.save()
        await self.render_q.put(j)
pipeline=Pipeline()

