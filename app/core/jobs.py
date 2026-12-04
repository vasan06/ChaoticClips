import asyncio,time,uuid,json,logging
from pathlib import Path
from app.config import settings
from dataclasses import dataclass,field
from app.models import JobRequest
@dataclass
class Job:
    req:JobRequest
    kind:str
    start:float
    end:float
    title:str
    id:str=field(default_factory=lambda:uuid.uuid4().hex)
    state:str='QUEUED'
    stage:str='QUEUED'
    progress:float=0
    message:str='Waiting'
    attempts:int=1
    created_at:float=field(default_factory=time.time)
    updated_at:float=field(default_factory=time.time)
    current_proc:object=None
    output_path:object=None
    source:object=None
    cancelled:bool=False
    def public(self):
        return dict(id=self.id,kind=self.kind,title=self.title,**self.req.model_dump(exclude={'start','end'}),start=self.start,end=self.end,state=self.state,stage=self.stage,progress=self.progress,message=self.message,attempts=self.attempts,created_at=self.created_at,updated_at=self.updated_at)
class JobStore:
    def __init__(self):
        self.jobs={}
        self.lock=asyncio.Lock()
    def save(self):
        path=settings.download_dir.parent/'clip_history.json'
        records=[dict(req=j.req.model_dump(),kind=j.kind,start=j.start,end=j.end,title=j.title,id=j.id,state=j.state,stage=j.stage,progress=j.progress,message=j.message,attempts=j.attempts,created_at=j.created_at,updated_at=j.updated_at,output_path=str(j.output_path) if j.output_path else None) for j in self.jobs.values() if j.kind=='final']
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            temp=path.with_suffix('.tmp')
            temp.write_text(json.dumps(records,ensure_ascii=False),encoding='utf-8')
            temp.replace(path)
        except OSError:logging.exception('History save failed')
    def restore(self):
        path=settings.download_dir.parent/'clip_history.json'
        if not path.exists():return
        try:
            for r in json.loads(path.read_text(encoding='utf-8')):
                r['req']=JobRequest.model_validate(r['req'])
                r['output_path']=Path(r['output_path']) if r.get('output_path') else None
                if r['state'] not in ('DONE','FAILED','CANCELLED'):
                    r.update(state='FAILED',message='Interrupted; retry available')
                if r['state']=='DONE' and (not r['output_path'] or not r['output_path'].is_file()):
                    r.update(state='FAILED',message='Export file missing')
                j=Job(**r);self.jobs[j.id]=j
        except Exception:logging.exception('History restore failed')
    async def add(self,j):
        async with self.lock:
            if len(self.jobs)>=200:
                old=next((k for k,v in self.jobs.items() if v.state in ('DONE','FAILED','CANCELLED')),None)
                if old is None: raise ValueError('Job capacity reached')
                self.jobs.pop(old)
            self.jobs[j.id]=j
            self.save()
    def snapshot(self): return [j.public() for j in self.jobs.values()]

