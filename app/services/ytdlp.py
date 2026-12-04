import json,sys,asyncio,logging
from app.core.errors import FetchError
from app.config import settings
from .proc import run
from app.models import VideoInfo
BASE=[sys.executable,'-m','yt_dlp','--js-runtimes','node','--no-playlist','--no-write-thumbnail','--no-write-subs','--no-write-auto-subs']
def audio_rank(f, language=None):
    note=(f.get('format_note') or '').lower()
    lang=f.get('language') or ''
    return ('original' in note, bool(language and lang==language), f.get('language_preference') or 0, f.get('ext')=='m4a', f.get('abr') or 0)
def audio_choices(formats,language=None):
    tracks=[f for f in formats if f.get('protocol') in ('http','https') and f.get('vcodec')=='none' and f.get('acodec') not in (None,'none')]
    choices={}
    for f in sorted(tracks,key=lambda f:audio_rank(f,language)):
        choices[f.get('language') or 'und']=f
    return choices
def original_audio(formats, language=None):
    tracks=audio_choices(formats,language)
    if not tracks:return None
    original=[f for f in tracks.values() if 'original' in (f.get('format_note') or '').lower()]
    if original:return max(original,key=lambda f:audio_rank(f,language))
    if language:
        matching=[f for f in tracks.values() if f.get('language')==language]
        if matching:return max(matching,key=lambda f:audio_rank(f,language))
    preferred=[f for f in tracks.values() if (f.get('language_preference') or 0)>=10]
    if preferred:return max(preferred,key=lambda f:audio_rank(f,language))
    if len(tracks)==1 and (not language or 'und' in tracks):
        return next(iter(tracks.values()))
    raise FetchError('Original audio track unavailable. Reload video and retry.')
async def fetch_info(url,job=None):
    try:
        d=json.loads(await run(BASE+['--skip-download','--socket-timeout','8','--retries','1','--extractor-retries','1','-j','--',url],job,timeout=65))
    except asyncio.TimeoutError:
        raise FetchError('YouTube did not respond within 65 seconds. Retry or check your connection.')
    except RuntimeError as exc:
        logging.warning('YouTube extraction failed: %s',exc)
        msg=str(exc).lower()
        if 'sign in' in msg or 'bot' in msg: raise FetchError('YouTube requires verification. Try another public video or update yt-dlp.')
        if 'unavailable' in msg or 'private' in msg: raise FetchError('Video unavailable or private.')
        raise FetchError('YouTube extraction failed. Check the URL, connection and local logs.')
    if not d.get('duration'): raise FetchError('Live streams or videos without a duration are not supported.')
    formats=d.get('formats',[])
    progressive=[f for f in formats if f.get('vcodec') not in (None,'none') and f.get('acodec') not in (None,'none') and f.get('protocol') in ('http','https') and f.get('ext')=='mp4']
    p=max(progressive,key=lambda f:(audio_rank(f,d.get('language'))[:3],f.get('height') or 0),default={})
    audio={}
    choices=audio_choices(formats,d.get("language"))
    if not p or choices:
        videos=[f for f in formats if f.get('protocol')=='https' and str(f.get('vcodec','')).startswith('avc1') and f.get('acodec')=='none' and 0<(f.get('height') or 0)<=480]
        audios=[f for f in formats if f.get('protocol')=='https' and f.get('ext')=='m4a' and f.get('vcodec')=='none']
        p=max(videos,key=lambda f:f.get('height') or 0,default={})
        audio=original_audio(formats,d.get('language')) or {}
    return VideoInfo(title=d['title'],duration=d['duration'],heights=sorted({f['height'] for f in formats if f.get('height')}),width=d.get('width') or p.get('width') or 0,height=d.get('height') or p.get('height') or 0,preview_url=p.get('url',''),audio_url=audio.get('url',''), audio_tracks=[{'language':k,'label':(f.get('format_note') or k).rsplit(', ',1)[0],'url':f['url']} for k,f in choices.items()],default_audio_language=(audio.get('language') or 'und') if audio else 'auto')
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

