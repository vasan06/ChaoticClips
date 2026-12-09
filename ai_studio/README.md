# ChaoticClips AI Studio

AI Studio runs independently from the clipper. Both products share the local web server. Studio uses its own SQLite databases, output folders and Windows credential-store entries. Run one Studio server process per runtime directory.

## Windows setup

Install Python 3.12, Node.js 22 or newer, FFmpeg and FFprobe. For Tamil and bilingual narration, install eSpeak NG and a Tamil-capable font such as Noto Sans Tamil, then ensure the executable is on PATH. A Tamil SAPI voice also works if installed. English supports a local SAPI voice on Windows and FFmpeg builds with libflite elsewhere.

From Git Bash in the ChaoticClips project folder:

```bash
bash ai_studio/start.sh
```

Open <http://127.0.0.1:8000/studio/> for Studio or use the Products menu to switch to Clipper. The script installs both products into the Studio Python environment, builds React and starts both apps. On Windows you can also run `start.bat`. For repeated starts with the environment and web build already in place:

```bash
ai_studio/.venv/Scripts/python.exe -m uvicorn app.unified:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

## Optional neural English narration

Install `kokoro-onnx` in the Studio virtual environment. Set `AI_STUDIO_KOKORO_MODEL` and `AI_STUDIO_KOKORO_VOICES` to the local paths of a compatible Kokoro v1.0 ONNX model and its voices binary before starting Studio. Set `AI_STUDIO_KOKORO_VOICE` to choose a voice, or use the default `af_heart`. Kokoro generation runs locally. The [Kokoro model is Apache-2.0 licensed](https://huggingface.co/hexgrad/Kokoro-82M). Tamil and bilingual jobs use the Tamil speech engine.

## Gemini and topic discovery

Create a Gemini API key for a Google AI Studio project with billing disabled. In Studio Settings, confirm the project's billing status and enter the key. Studio saves it in the OS credential store. For a temporary shell session you can instead supply `GEMINI_API_KEY` and `GEMINI_FREE_TIER_ONLY=1`. The confirmation records your project's status. Gemini's text-generation API exposes no billing-status check for its caller, so keep billing disabled at the project itself.

Topic discovery and verified excerpts come from public Wikimedia sources. The pinned Gemini Flash-Lite model plans original scripts and visuals using those excerpts. Quota exhaustion can delay or fail a job. Review that each cited passage supports its claim before release.

## YouTube configuration

1. Enable YouTube Data API v3 in your Google project and create a web OAuth client. If your consent screen is in testing, add your Google account as a test user. Authorize the exact redirect URI `http://127.0.0.1:8000/studio/api/youtube/callback`.
2. In Git Bash, set your OAuth client ID and store the client secret when prompted.

   ```bash
   export YOUTUBE_CLIENT_ID='your-oauth-client-id'
   ai_studio/.venv/Scripts/python.exe -m keyring set chaoticclips-ai-studio oauth-client-secret
   bash ai_studio/start.sh
   ```

3. Connect a channel in Studio, then queue an upload from a completed job. Review audience, disclosure, visibility and schedule before approving. Automation uses manual approval by default. An explicitly automatic workflow with no time requests immediate public publishing. An automatic workflow with a time schedules the next eligible occurrence in its configured time zone. Emergency stop prevents new workflow dispatch and requests that upload workers stop before their next step.

The quota display estimates general quota and upload usage by this Studio instance. Google Cloud Console shows the project-wide quota. YouTube can restrict uploads from unaudited projects to private visibility. Shorts cover selection, related videos, end screens and thumbnail A/B tests require supported YouTube interfaces. Review the generated upload checklist for each video.

## Outputs and recovery

Job files are in `ai_studio/runtime/jobs/<job-id>/` by default. Set `AI_STUDIO_RUNTIME` to use a different directory, such as one for tests. The job history shows completed stages and files. Pause and cancel take effect at the current production stage boundary. Retry starts with the last incomplete stage. For watched folders, place the file in the folder after the producing application closes it. Studio checks that the MP4 remains stable, probes the streams and checks the contents against previous imports.

See each package's QA report for checks performed and review items. English and Tamil captions use the narration segment timings. For optional word-level alignment, install `faster-whisper` in the Studio environment and set `AI_STUDIO_WHISPER_MODEL` to a local multilingual CTranslate2 model directory. The recognizer aligns timing against the script and does not replace its words. Review names and Tamil pronunciation before publishing. The default CPU renderer creates stylized motion graphics locally. For compatible FFmpeg builds, set `AI_STUDIO_GPU_ENCODER` to `h264_nvenc`, `h264_qsv` or `h264_amf`.

## Verification

Generate the 22-second source-checked demo without credentials:

```bash
ai_studio/.venv/Scripts/python.exe -m ai_studio.sample ai_studio/runtime/samples/saturn-en
```

The generated folder contains `final.mp4` and `package.zip`. To generate another sample, choose an empty output directory.

Run from the project root after setting up the Studio environment:

```bash
ai_studio/.venv/Scripts/python.exe -m unittest -v ai_studio.test_studio ai_studio.test_publishing
ai_studio/.venv/Scripts/python.exe -m unittest discover -s ai_studio/tests -v
```

Test credentials are mocked. To verify a live connection yourself, connect via OAuth and choose the visibility appropriate to your account and project.

## Dependencies

FastAPI and Uvicorn are MIT/BSD licensed, React and Vite are MIT, Pillow is MIT-CMU (12.3; earlier supported releases use HPND), Python Keyring is MIT, HTTPX is BSD-3-Clause, Requests is Apache-2.0, and tzdata is Apache-2.0. FFmpeg's license depends on its build (LGPL or GPL). eSpeak NG is GPL-3.0 and Flite uses a permissive BSD-style license. Studio invokes installed system binaries. The generated audio bed, sound effects and motion graphics are assembled locally. Check the license for any font or media you add.
