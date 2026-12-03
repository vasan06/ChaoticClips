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
2. Enter start/end times as MM:SS or HH:MM:SS, e.g. 15:30. Set maximum clip duration in seconds; the end point auto-calculates and clamps to video duration.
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

## Export troubleshooting

- Pasting a YouTube URL supports **preview only**. To save clips, upload an original video file you own or are authorized to edit (the video must match the selected timestamps).
- Open `/api/health` to check whether `ffmpeg` and `ffprobe` are installed on the computer running the server.
- If the file duration is shorter than your marked clip, adjust the timestamps to fit it.
- The interface now accepts `15:30` and `01:15:30` timestamp formats, as well as numeric seconds for AI-imported suggestions.

## Preview controls & timestamps

The timeline now has time tick labels, a jump-to-timestamp field, and a **Preview marked clip** action. Click the preview action to play the selected interval in the source YouTube embedded player (or your local source) and stop automatically at the end. The embedded YouTube video does not expose frames to the vertical preview or MP4 export. An uploaded matching authorized source file is needed to export. If your URL-only workflow is the goal, YouTube's embedded player and API cannot support direct downloading.

## V3 — desktop and mobile editing workflow

**Desktop:** Run `run.bat` or `uvicorn app:app --host 127.0.0.1 --port 8000` and open `http://127.0.0.1:8000`.

**Phone on the same trusted Wi-Fi network:** Run `run-mobile.bat`. Find your PC IPv4 address using `ipconfig` and visit `http://YOUR_PC_IP:8000` from the phone. If Windows Firewall asks, allow Python only on **Private networks**; do not expose this unauthenticated development server to the public internet.

1. Paste a YouTube URL and choose **Load preview**. The reference plays using the YouTube IFrame API; it is not downloaded. Some publishers disallow embedding, so playback may be unavailable for some videos.
2. Enter timestamps as `15:30` or `01:15:30`; use the timeline ruler, selected-range indicator, **Jump to** field, and **Preview marked clip**.
3. Optionally import clip suggestions as JSON, using `MM:SS`, `HH:MM:SS`, or numeric seconds.
4. For MP4 export, select **Add authorized source for MP4 export** and choose a video file you own or are permitted to edit, matching the reference's timestamps. Toggle between **YouTube reference** and **Export media** without discarding the reference URL.
5. Inspect the 9:16 preview, choose center-crop or pad, and export a 720p/1080p MP4. Captions render with an installed font on Windows, Linux or macOS when available.

**No URL-only download:** The YouTube IFrame player does not expose media bytes. Importing a permitted source file is mandatory for exports. A public third-party YouTube URL alone is not evidence of permission to download or republish.

**Testing:** `pip install -r requirements-dev.txt` then `python -m unittest discover -s tests -v`. These tests generate short synthetic sample videos and verify FFmpeg video export, captions, and clip validation. Browser smoke checks at desktop and phone viewport sizes are useful but do not substitute for physical-device testing.
