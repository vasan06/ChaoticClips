"""Serve the clipper and AI Studio through one local ASGI server."""

from contextlib import AsyncExitStack, asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from app.main import app as clipper

os.environ.setdefault(
    "YOUTUBE_REDIRECT_URI", "http://127.0.0.1:8000/studio/api/youtube/callback"
)

from ai_studio.main import app as studio


@asynccontextmanager
async def lifespan(app):
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(clipper.router.lifespan_context(clipper))
        await stack.enter_async_context(studio.router.lifespan_context(studio))
        yield


app = FastAPI(
    title="ChaoticClips", lifespan=lifespan,
    docs_url=None, redoc_url=None, openapi_url=None,
)
@app.get("/studio", include_in_schema=False)
def studio_index():
    return RedirectResponse("/studio/", status_code=307)


app.mount("/studio", studio)
app.mount("/", clipper)
