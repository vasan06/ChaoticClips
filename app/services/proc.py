import asyncio, logging
from app.config import settings
async def run(args,job=None,callback=None,timeout=None):
    logging.debug('Executing %s',args[0])
    p=await asyncio.create_subprocess_exec(*map(str,args),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,limit=16*1024*1024)
    if job: job.current_proc=p
    async def read():
        out=[]
        async for line in p.stdout:
            s=line.decode(errors='replace').strip()
            out.append(s)
            if callback: callback(s)
        return '\n'.join(out)
    tasks=[asyncio.create_task(read()),asyncio.create_task(p.stderr.read())]
    try:
        out,err=await asyncio.wait_for(asyncio.gather(*tasks),timeout or settings.subprocess_timeout)
        await p.wait()
        if p.returncode: raise RuntimeError(err.decode(errors='replace')[-1500:])
        if err: logging.debug('Subprocess diagnostics: %s',err.decode(errors='replace')[-1500:])
        return out
    finally:
        if p.returncode is None:
            p.kill()
            try: await asyncio.wait_for(p.communicate(),3)
            except (asyncio.TimeoutError,RuntimeError):
                logging.warning("Subprocess pipe cleanup exceeded deadline")
        if job: job.current_proc=None

