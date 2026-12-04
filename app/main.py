import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from app.config import settings
from app.core.errors import FetchError
from app.logging_setup import setup
from app.core.pipeline import pipeline
from app.api.routes import router
from app.api.ws import router as ws_router
@asynccontextmanager
async def lifespan(app):
    settings.prepare();setup(settings.log_level)
    for p in settings.tmp_dir.iterdir():
        if p.is_file():p.unlink()
    pipeline.start()
    try:yield
    finally:await pipeline.stop()
def create_app():
    app=FastAPI(title='ChaoticClips',lifespan=lifespan)
    @app.exception_handler(FetchError)
    async def fetch_error(request:Request,exc):return JSONResponse({'detail':str(exc)},502)
    @app.exception_handler(ValueError)
    async def invalid(request:Request,exc):return JSONResponse({'detail':str(exc)},422)
    @app.exception_handler(Exception)
    async def error(request:Request,exc):
        logging.exception('Request failed',exc_info=exc)
        return JSONResponse({'detail':'Operation failed. See local logs.'},500)
    app.include_router(router);app.include_router(ws_router)
    app.mount('/',StaticFiles(directory='web',html=True),name='web')
    return app
app=create_app()

