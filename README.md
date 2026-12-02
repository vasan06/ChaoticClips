# ChaoticClips Studio

A lightweight, local-first video editor. Preview YouTube videos using the official embedded player without downloading them. Mark clips, set a maximum clip length, import AI suggestions, preview 9:16 crops, and export clips **from media you own or are authorized to edit**.

## Start

Install Python 3.10+, FFmpeg and ffprobe (available on PATH).

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000

Or run `run.bat` on Windows after installing FFmpeg and Python.

## How it works

1. Paste a YouTube URL; its video plays via the YouTube IFrame API. **No YouTube content is downloaded**.
2. Select a start point and maximum clip duration in seconds. The end point is calculated automatically (clamped to video duration).
3. Mark multiple clips; optionally paste AI suggestions as JSON: `[{"start":75,"end":120,"title":"Highlight","caption":"On-screen caption"}]`.
4. Import an original local MP4/WebM/MOV that you have permission to edit to enable frame-accurate 9:16 preview and MP4 export. It should match the timing of the referenced video. A YouTube iframe alone does not expose media pixels to an editor or exporter.
5. Preview your crop, select 720p or 1080p, choose whether to burn captions, then export clips individually or all at once.

Exports are FFmpeg-encoded H.264/AAC MP4s, cropped to 9:16 (1080×1920 or 720×1280), with a black-background option for letterboxing. Source uploads are stored temporarily and removed when the session expires; use **Clear source** to delete immediately. Clip exports are delivered as downloads; the server cleans temporary export files after the response.

## Limits and scope

- No automated transcription, AI model/API dependency, YouTube scraping/downloading, or YouTube publishing.
- External agents produce suggested timestamps/captions; review them in the editor.
- Export requires your own media file. YouTube embedded playback cannot be used as a source for FFmpeg.
- Upload limit: 2 GiB. Local single-user use only, not hardened for public hosting.
- Video encoding time depends on hardware and duration; no 30-second speed guarantee.
- Captions are simple per-clip overlays. Advanced word-level synchronized subtitles are a future enhancement.

## Tests

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## License

MIT (see LICENSE).
