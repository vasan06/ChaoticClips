from typing import Literal
from urllib.parse import urlsplit
from pydantic import BaseModel, Field, field_validator
class URLRequest(BaseModel):
    url: str
    @field_validator('url')
    @classmethod
    def validate_url(cls,v):
        p=urlsplit(v)
        if p.scheme not in ('https','http') or p.hostname not in ('youtube.com','www.youtube.com','m.youtube.com','youtu.be') or p.username or p.password or p.port not in (None,80,443): raise ValueError('Only YouTube URLs are accepted')
        return v
class JobRequest(URLRequest):
    audio_language: str=Field("auto",max_length=40)
    clip_name: str=Field("",max_length=100)
    start: str|float
    duration: str|float|None=None
    end: str|float|None=None
    quality: Literal['360','480','720','1080','1440','2160','best']='1080'
    aspect: Literal['original','9:16','1:1','4:5']='9:16'
    fit_mode: Literal['crop','blur','pad']='crop'
    crop_x: float=Field(.5,ge=0,le=1)
class VideoInfo(BaseModel):
    title:str
    duration:float
    heights:list[int]
    width:int
    height:int
    preview_url:str
    audio_url:str=""
    audio_tracks:list[dict[str,str]]=Field(default_factory=list)
    default_audio_language:str="auto"

