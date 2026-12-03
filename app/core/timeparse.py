import math
from .errors import InvalidInput
def parse_time(value):
    try:
        parts=str(value).strip().split(':')
        if not 1<=len(parts)<=3: raise ValueError()
        nums=list(map(float,parts))
        if any(not math.isfinite(n) or n<0 for n in nums): raise ValueError()
        if len(nums)>1 and (any(n>=60 for n in nums[1:]) or any(n%1 for n in nums[:-1])): raise ValueError()
        return sum(n*60**i for i,n in enumerate(reversed(nums)))
    except (ValueError,TypeError): raise InvalidInput('Invalid time format')
def resolve_range(start,duration,end,total,maximum=1800):
    s=parse_time(start)
    e=parse_time(end) if end is not None else s+parse_time(duration)
    if duration is not None and end is not None and abs(s+parse_time(duration)-e)>0.01: raise InvalidInput('End and duration disagree')
    e=min(e,total)
    if s>=total or e<=s or e-s>maximum: raise InvalidInput('Invalid clip range or duration')
    return s,e

