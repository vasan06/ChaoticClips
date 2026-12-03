def build_filter(src_w,src_h,aspect,fit_mode,crop_x,max_h):
    even=lambda n:max(2,int(n)//2*2)
    if aspect=='original':
        factor=min(1,max_h/src_h)
        w,h=even(src_w*factor),even(src_h*factor)
        return f'scale={w}:{h}',w,h
    a,b=map(int,aspect.split(':'))
    short=min(src_w,src_h,max_h)
    w,h=even(short*a/min(a,b)),even(short*b/min(a,b))
    if fit_mode=='crop':
        r=w/h
        cw,ch=even(min(src_w,src_h*r)),even(min(src_h,src_w/r))
        x=even((src_w-cw)*crop_x) if src_w-cw>=2 else 0
        x=min(x,src_w-cw)
        return f'crop={cw}:{ch}:{x}:{(src_h-ch)//2},scale={w}:{h}',w,h
    if fit_mode=='pad': return f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black',w,h
    return f'split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=20:5[bg];[b]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2',w,h

