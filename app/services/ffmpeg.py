import json
from .proc import run
from .reframe import build_filter
async def probe(path,job=None):
    return json.loads(await run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',path],job))
async def render(job,src,dst):
    data=await probe(src,job)
    v=next(s for s in data['streams'] if s['codec_type']=='video')
    h=480 if job.kind=='preview' else (9999 if job.req.quality=='best' else int(job.req.quality))
    filt,w,height=build_filter(v['width'],v['height'],job.req.aspect,job.req.fit_mode,job.req.crop_x,h)
    def progress(s):
        if s.startswith('out_time_us='):
            try: job.progress=min(99,65+34*int(s.split('=')[1])/1e6/(job.end-job.start))
            except ValueError: pass
    await run(['ffmpeg','-nostdin','-y','-i',src,'-t',str(job.end-job.start),'-vf',filt,'-c:v','libx264','-threads','2','-preset','ultrafast' if job.kind=='preview' else 'veryfast','-crf','28' if job.kind=='preview' else '20','-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-movflags','+faststart','-progress','pipe:1',dst],job,progress)


async def render_remote(job,dst):
    import sys
    from .range_proxy import RangeProxy
    from .ytdlp import BASE,audio_rank,audio_choices,original_audio
    from app.config import settings
    h=settings.preview_max_height if job.kind=='preview' else (9999 if job.req.quality=='best' else int(job.req.quality))
    data=json.loads(await run(BASE+['--socket-timeout','8','--retries','1','-j','--',job.req.url],job,timeout=65))
    formats=data['formats']
    videos=[f for f in formats if f.get('protocol')=='https' and f.get('vcodec') not in (None,'none') and 0<(f.get('height') or 0)<=h]
    audios=[f for f in formats if f.get('protocol')=='https' and f.get('vcodec')=='none' and f.get('ext')=='m4a']
    if not videos:raise RuntimeError('No compatible video stream')
    v=max(videos,key=lambda f:(f.get('height',0),str(f.get('vcodec','')).startswith('avc1'),f.get('tbr') or 0))
    if job.kind!='preview' and job.req.quality!='best' and v['height']<h:raise RuntimeError('Requested quality is unavailable in compatible streams')
    choices=audio_choices(formats,data.get('language'))
    selected=original_audio(formats,data.get('language'))
    if selected is not None:job.message='Original audio: '+(selected.get('language') or 'source')
    separate=selected is not None
    if not separate and v.get('acodec') in (None,'none'):raise RuntimeError('No compatible audio stream')
    streams=[v,selected] if separate else [v]
    filt,w,height=build_filter(v['width'],v['height'],job.req.aspect,job.req.fit_mode,job.req.crop_x,h)
    job.message='Rendering original audio: '+((selected or v).get('language') or 'source')
    def progress(s):
        if s.startswith('out_time_us='):
            try:job.progress=min(99,10+89*int(s.split('=')[1])/1e6/(job.end-job.start))
            except ValueError:pass
    hardware=job.kind!='preview' and max(w,height)>1920
    encoder=['-c:v','h264_amf','-quality','speed','-rc','cqp','-qp_i','22','-qp_p','23','-qp_b','25'] if hardware else ['-c:v','libx264','-preset','ultrafast','-threads','2','-crf','23']
    high=job.kind!="preview" and v["height"]>1080
    with RangeProxy(streams) as urls:
        args=['ffmpeg','-nostdin','-y']
        for url in urls:args+=['-rw_timeout','60000000' if high else '15000000','-ss',str(job.start),'-i',url]
        args+=['-t',str(job.end-job.start),'-map','0:v:0','-map','1:a:0' if separate else '0:a:0','-vf',filt,'-r','30',*encoder,'-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart','-progress','pipe:1',dst]
        timeout=max(900,20*(job.end-job.start)+120) if high else max(90,3*(job.end-job.start)+30)
        try:
            await run(args,job,progress,timeout=timeout)
        except Exception as exc:
            if not hardware or job.cancelled or not any(x in str(exc).lower() for x in ('amf','encoder','encoding')):raise
            i=args.index('-c:v')
            args[i:i+len(encoder)]=['-c:v','libx264','-preset','ultrafast','-threads','4','-crf','23']
            await run(args,job,progress,timeout=timeout)
    result=await probe(dst,job)
    if abs(float(result['format']['duration'])-(job.end-job.start))>1:raise RuntimeError('Output duration mismatch')
