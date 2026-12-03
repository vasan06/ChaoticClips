from pathlib import Path
import shutil, sys
from pydantic_settings import BaseSettings, SettingsConfigDict
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    host: str = '127.0.0.1'
    port: int = 8000
    fetch_workers: int = 2
    clip_workers: int = 3
    render_workers: int = 2
    download_dir: Path = Path('downloads')
    tmp_dir: Path = Path('tmp')
    max_clip_seconds: int = 1800
    subprocess_timeout: int = 900
    preview_max_height: int = 480
    log_level: str = 'INFO'
    def prepare(self):
        for p in (self.download_dir,self.tmp_dir,Path('logs')): p.mkdir(exist_ok=True,parents=True)
        for exe in ('ffmpeg','ffprobe'):
            if not shutil.which(exe): raise RuntimeError(f'{exe} missing from PATH')
        import yt_dlp
settings = Settings()

