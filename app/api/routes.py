from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from app.models import URLRequest,JobRequest
from app.core.pipeline import pipeline
router=APIRouter(prefix='/api')
def get(id):
    j=pipeline.store.jobs.get(id)
    if not j:raise HTTPException(404,'Job not found')
    return j
@router.post('/info')
async def info(req:URLRequest):return await pipeline.info(req.url)
@router.post('/jobs',status_code=202)
async def submit(req:JobRequest):return (await pipeline.submit(req,'final')).public()
@router.post('/preview',status_code=202)
async def preview(req:JobRequest):return (await pipeline.submit(req,'preview')).public()
@router.get('/jobs')
async def jobs():return pipeline.store.snapshot()
@router.get('/jobs/{id}')
async def job(id:str):return get(id).public()
@router.post('/jobs/{id}/cancel')
async def cancel(id:str):
    j=get(id);await pipeline.cancel(j);return j.public()
@router.post('/jobs/{id}/retry')
async def retry(id:str):
    j=get(id);await pipeline.retry(j);return j.public()
def file(id,kind):
    j=get(id)
    if j.kind!=kind or j.state!='DONE' or not j.output_path or not j.output_path.exists():raise HTTPException(404,'File unavailable')
    return FileResponse(j.output_path,media_type='video/mp4',filename=j.output_path.name if kind=='final' else None)
@router.get('/files/{id}')
async def final_file(id:str):return file(id,'final')
@router.get('/preview/{id}')
async def preview_file(id:str):return file(id,'preview')

