# ChaoticClips
Local YouTube segment editor. Use only content you own or have permission to download; respect YouTube terms.
## Run both products

Run `start.bat` on Windows, or `bash ai_studio/start.sh` in Git Bash. Open
<http://127.0.0.1:8000/> for Clipper or <http://127.0.0.1:8000/studio/> for AI
Studio. Use the Products menu in either app to switch. See
[AI Studio setup](ai_studio/README.md) for dependencies and OAuth setup.

## Clipper-only setup
Python 3.11+, FFmpeg and FFprobe on PATH. Create a virtual environment and install requirements.txt.
Run: .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
Open http://127.0.0.1:8000.
## Usage
Load a URL, select start/end or duration, quality, aspect and framing. Play the bounded clip preview, optionally render an exact preview, then submit a final clip. Download from the jobs panel.
## Architecture
FastAPI, asyncio queues, bounded metadata fetches, clip and render workers, yt-dlp section extraction and FFmpeg rendering. WebSocket job snapshots. Outputs in downloads; temporary clips in tmp; rotating logs in logs.
## Configuration
See .env.example for worker counts, timeouts, directories, clip limit and preview quality. Keep host on loopback.
## Troubleshooting
Update yt-dlp with pip install -U yt-dlp for extractor errors. Check FFmpeg on PATH and logs/app.log. YouTube may restrict direct preview streams or require authentication.
## License
MIT.

