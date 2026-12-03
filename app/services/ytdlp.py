import json,sys,asyncio,logging
from app.core.errors import FetchError
from app.config import settings
from .proc import run
from app.models import VideoInfo
BASE=[sys.executable,'-m','yt_dlp','--js-runtimes','node','--no-playlist','--no-write-thumbnail','--no-write-subs','--no-write-auto-subs']
async def fetch_info(url,job=None):
    try:
        d=json.loads(await run(BASE+['--skip-download','--socket-timeout','8','--retries','1','--extractor-retries','1','-j','--',url],job,timeout=30))
    except asyncio.TimeoutError:
        raise FetchError('YouTube did not respond within 30 seconds. Retry or check your connection.')
    except RuntimeError as exc:
        logging.warning('YouTube extraction failed: %s',exc)
        msg=str(exc).lower()
        if 'sign in' in msg or 'bot' in msg: raise FetchError('YouTube requires verification. Try another public video or update yt-dlp.')
        if 'unavailable' in msg or 'private' in msg: raise FetchError('Video unavailable or private.')
        raise FetchError('YouTube extraction failed. Check the URL, connection and local logs.')
    if not d.get('duration'): raise FetchError('Live streams or videos without a duration are not supported.')
    formats=d.get('formats',[])
    progressive=[f for f in formats if f.get('vcodec') not in (None,'none') and f.get('acodec') not in (None,'none') and f.get('protocol') in ('http','https') and f.get('ext')=='mp4']
    p=max(progressive,key=lambda f:f.get('height') or 0,default={})
    audio={}
    if not p:
        videos=[f for f in formats if f.get('protocol')=='https' and str(f.get('vcodec','')).startswith('avc1') and (f.get('height') or 0)<=480]
        audios=[f for f in formats if f.get('protocol')=='https' and f.get('ext')=='m4a' and f.get('vcodec')=='none']
        p=max(videos,key=lambda f:f.get('height') or 0,default={})
        audio=max(audios,key=lambda f:f.get('abr') or 0,default={})
    return VideoInfo(title=d['title'],duration=d['duration'],heights=sorted({f['height'] for f in formats if f.get('height')}),width=d.get('width') or p.get('width') or 0,height=d.get('height') or p.get('height') or 0,preview_url=p.get('url',''),audio_url=audio.get('url',''))
async def download_section(job):
    h=settings.preview_max_height if job.kind=='preview' else (9999 if job.req.quality=='best' else int(job.req.quality))
    selector=f'bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<={h}]+bestaudio/best[height<={h}]'
    target=settings.tmp_dir/f'{job.id}.%(ext)s'
    def progress(s):
        try: job.progress=min(65,10+float(s.strip().rstrip('%'))*.55)
        except ValueError: pass
    await run(BASE+['--force-ipv4','--socket-timeout','10','--retries','1','--extractor-retries','1','--downloader-args','ffmpeg_i:-rw_timeout 15000000','-f',selector,'--download-sections',f'*{job.start}-{job.end}','--newline','--progress-template','%(progress._percent_str)s','--merge-output-format','mp4','-o',str(target),'--',job.req.url],job,progress,timeout=min(600,max(90,2*(job.end-job.start)+45)))
    candidates=[p for p in settings.tmp_dir.glob(job.id+'.*') if p.suffix in ('.mp4','.mkv','.webm')]
    if not candidates: raise RuntimeError('No clip produced')
    return candidates[0]

