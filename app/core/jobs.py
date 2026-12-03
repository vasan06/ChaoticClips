import asyncio,time,uuid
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
        return dict(id=self.id,kind=self.kind,**self.req.model_dump(exclude={'start','end'}),start=self.start,end=self.end,state=self.state,stage=self.stage,progress=self.progress,message=self.message,attempts=self.attempts,created_at=self.created_at,updated_at=self.updated_at)
class JobStore:
    def __init__(self):
        self.jobs={}
        self.lock=asyncio.Lock()
    async def add(self,j):
        async with self.lock:
            if len(self.jobs)>=200:
                old=next((k for k,v in self.jobs.items() if v.state in ('DONE','FAILED','CANCELLED')),None)
                if old is None: raise ValueError('Job capacity reached')
                self.jobs.pop(old)
            self.jobs[j.id]=j
    def snapshot(self): return [j.public() for j in self.jobs.values()]

