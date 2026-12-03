import asyncio
from fastapi import APIRouter,WebSocket,WebSocketDisconnect
from app.core.pipeline import pipeline
router=APIRouter()
@router.websocket('/ws/jobs')
async def ws(socket:WebSocket):
    await socket.accept()
    try:
        while True:
            await socket.send_json(pipeline.store.snapshot())
            await asyncio.sleep(.5)
    except (WebSocketDisconnect,RuntimeError):pass

