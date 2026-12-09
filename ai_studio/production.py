"""Resumable local production and import stages for AI Studio."""

import json
import math
import os
import re
import shutil
import subprocess
import struct
import textwrap
import unicodedata
import wave
from difflib import SequenceMatcher
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageDraw

try:
    from . import motion
except ImportError:
    import motion


STAGES = (
    "brief", "research", "angle", "script", "shots", "voiceover", "visuals",
    "assembly", "captions", "sound", "thumbnails", "metadata", "qa", "package",
)
IMPORT_STAGES = ("brief", "import", "thumbnails", "metadata", "qa", "package")
FPS = 30
SAMPLE_RATE = 48000


def write(path, content):
    temporary = path.with_suffix(path.suffix + ".work")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def dump(path, value):
    write(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def execute(arguments, directory, *, env=None):
    try:
        result = subprocess.run(
            [str(argument) for argument in arguments], cwd=directory,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, env=env,
        )
    except FileNotFoundError as error:
        raise RuntimeError(f"{arguments[0]} is required on PATH.") from error
    if result.returncode:
        details = result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"{arguments[0]} failed: {details[-1800:]}")
    return result


def ffmpeg(directory, *arguments):
    return execute(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *arguments], directory)


def alias(source, target):
    candidate = target.with_suffix(".work")
    candidate.unlink(missing_ok=True)
    try:
        os.link(source, candidate)
    except OSError:
        shutil.copyfile(source, candidate)
    candidate.replace(target)


def script(directory):
    return load(directory / "script.json")


def beats(directory):
    data = script(directory)
    return data.get("lines") or data["beats"]


def resolution(brief):
    return (1080, 1920) if brief["format"] == "short" else (1920, 1080)


def remember_brief(directory, brief):
    for field in ("title", "format", "duration", "language"):
        if field not in brief:
            raise ValueError(f"Missing production field: {field}.")
    if brief["format"] not in {"short", "long"} or brief["language"] not in {"en", "ta", "bilingual"}:
        raise ValueError("Choose short or long format and English, Tamil, or bilingual narration.")
    duration = float(brief["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Video duration must be positive.")
    if brief["format"] == "short" and not brief.get("imported") and not 15 <= duration <= 30:
        raise ValueError("Shorts must be 15–30 seconds.")
    width, height = resolution(brief)
    allowed = {
        "title", "instructions", "format", "duration", "language", "style", "niche", "content_type",
        "audience", "channel", "voice", "sample", "imported", "made_for_kids", "synthetic_content",
    }
    value = {field: brief[field] for field in allowed if field in brief}
    value["width"], value["height"] = width, height
    value.setdefault("audience", "General 18–34, curious mobile viewers")
    value.setdefault("channel", "{CHANNEL}")
    dump(directory / "brief.json", value)


def storyboard(directory, brief):
    planned = []
    lines = beats(directory)
    style = motion.style_name(script(directory).get("style") or brief.get("style", "auto"))
    palette = motion.PALETTES[style]
    maximum = 2 if brief["format"] == "short" else 6
    for index, line in enumerate(lines):
        start = round(index * float(brief["duration"]) / len(lines), 3)
        end = round((index + 1) * float(brief["duration"]) / len(lines), 3)
        planned.append({"start": start, "end": end, "speech_end": end})
    shots = timed_shots(lines, planned, maximum)
    dump(directory / "shotlist.json", shots)
    write(directory / "style_bible.md", (
        f"# {style.title()} style\n\n"
        f"Palette {', '.join(palette)}. Typography uses one sans-serif family per language.\n\n"
        "Keep the same circular head, two-dot expression, and articulated limbs wherever the original "
        "guide character appears. Use clean silhouettes, rounded corners and steady line weight. "
        "Push in on details that the narration calls out. Keep text away from the right and lower "
        "screen edges. Use hard cuts between related compositions and changes in framing.\n"
    ))


def timed_shots(lines, timing, maximum):
    shots = []
    for index, (line, span) in enumerate(zip(lines, timing, strict=True)):
        count = max(1, math.ceil((span["end"] - span["start"]) / maximum))
        for part in range(count):
            start = span["start"] + (span["end"] - span["start"]) * part / count
            end = span["start"] + (span["end"] - span["start"]) * (part + 1) / count
            shots.append({
                "id": f"S{len(shots) + 1:03}", "start": round(start, 3), "end": round(end, 3),
                "beat": index, "variant": part + index, "vo": line["vo"],
                "visual_type": "motion_graphic", "prompt": line.get("visual", ""),
                "motif": line.get("motif", "kinetic"), "on_screen_text": line.get("on_screen_text", ""),
                "sfx": line.get("sfx") or "soft accent", "transition": "cut",
                "source_ids": list(dict.fromkeys(item["id"] for item in line.get("evidence", []))),
            })
    return shots


def wav_length(path):
    with wave.open(str(path), "rb") as stream:
        return stream.getnframes() / stream.getframerate()


def local_kokoro():
    model = os.environ.get("AI_STUDIO_KOKORO_MODEL")
    voices = os.environ.get("AI_STUDIO_KOKORO_VOICES")
    if not model and not voices:
        return None
    if not all(value and Path(value).is_file() for value in (model, voices)):
        raise RuntimeError("Set AI_STUDIO_KOKORO_MODEL and AI_STUDIO_KOKORO_VOICES to local Kokoro files.")
    try:
        from kokoro_onnx import Kokoro
    except ImportError as error:
        raise RuntimeError("Install the optional kokoro-onnx package to use the configured Kokoro files.") from error
    return Kokoro(model, voices)


def kokoro_line(engine, text, target):
    samples, rate = engine.create(
        text, voice=os.environ.get("AI_STUDIO_KOKORO_VOICE", "af_heart"), speed=1.0, lang="en-us",
    )
    with wave.open(str(target), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes((samples.clip(-1.0, 1.0) * 32767).astype("<i2").tobytes())


def windows_voice(directory, filename, tamil):
    command = (
        "$ErrorActionPreference = 'Stop'; "
        "Add-Type -AssemblyName System.Speech; "
        "$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$culture = $env:AI_STUDIO_SAPI_CULTURE; "
        "$match = $voice.GetInstalledVoices() | Where-Object { "
        "$_.Enabled -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq $culture "
        "} | Select-Object -First 1; "
        "if (!$match) { throw ('Missing local speech voice for ' + $culture) }; "
        "$voice.SelectVoice($match.VoiceInfo.Name); "
        "$voice.SetOutputToWaveFile($env:AI_STUDIO_SAPI_OUTPUT); "
        "$voice.Speak([IO.File]::ReadAllText($env:AI_STUDIO_SAPI_INPUT)); "
        "$voice.Dispose()"
    )
    variables = {
        **os.environ, "AI_STUDIO_SAPI_CULTURE": "ta" if tamil else "en",
        "AI_STUDIO_SAPI_INPUT": str(directory / f"{filename}.txt"),
        "AI_STUDIO_SAPI_OUTPUT": str(directory / f"{filename}_raw.wav"),
    }
    execute(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            directory, env=variables)


def narration(directory, brief):
    audio = directory / "audio"
    audio.mkdir(exist_ok=True)
    tamil = brief["language"] in {"ta", "bilingual"}
    voice = shutil.which("espeak-ng") or shutil.which("espeak")
    kokoro = None if tamil else local_kokoro()
    if tamil and not voice and os.name != "nt":
        raise RuntimeError("Tamil narration requires the local eSpeak NG executable on PATH.")
    duration = float(brief["duration"])
    lines = beats(directory)
    measures = []
    engine = ("Kokoro" if kokoro else "eSpeak NG" if voice else
              "Windows System.Speech" if os.name == "nt" else "Flite")
    write(audio / "narrator.txt", f"{engine}\n")
    for index, line in enumerate(lines):
        filename = f"audio/line_{index:03}"
        value = line["vo"]
        if not tamil:
            value = value.translate(str.maketrans("‘’“”—–", "\'\'\"\"--"))
        write(directory / f"{filename}.txt", value)
        if kokoro:
            kokoro_line(kokoro, line["vo"], directory / f"{filename}_raw.wav")
        elif voice:
            execute([voice, "-v", "ta" if tamil else "en-us", "-s", "157",
                     "-f", f"{filename}.txt", "-w", f"{filename}_raw.wav"], directory)
        elif os.name == "nt":
            windows_voice(directory, filename, tamil)
        else:
            ffmpeg(directory, "-f", "lavfi", "-i", f"flite=textfile={filename}.txt:v=slt",
                   f"{filename}_raw.wav")
        ffmpeg(directory, "-i", f"{filename}_raw.wav", "-af",
               "silenceremove=start_periods=1:start_duration=0.025:start_threshold=-48dB:"
               "stop_periods=-1:stop_duration=0.22:stop_threshold=-48dB:stop_silence=0.10",
               "-ar", SAMPLE_RATE, "-ac", 1, f"{filename}_clean.wav")
        length = wav_length(directory / f"{filename}_clean.wav")
        if length < 0.15:
            raise ValueError(f"Narration line {index + 1} contains no usable speech.")
        measures.append(length)

    padding = min(0.22, duration / len(lines) * 0.12)
    tempo = sum(measures) / (duration - padding * len(lines))
    if not 0.66 <= tempo <= 1.52:
        raise ValueError(
            f"The drafted narration lasts {sum(measures):.1f}s for a {duration:g}s video. "
            "Regenerate the script at a closer length or change the requested duration."
        )
    timing, file_rows = [], []
    cursor = 0
    for index, length in enumerate(measures):
        base = f"audio/line_{index:03}"
        final = f"{base}.wav"
        span = length / tempo + padding
        end = duration if index == len(measures) - 1 else cursor + span
        ffmpeg(directory, "-i", f"{base}_clean.wav", "-af",
               f"atempo={tempo:.8f},apad,atrim=duration={end - cursor:.8f}",
               "-ar", SAMPLE_RATE, "-ac", 1, final)
        speech_end = min(end, cursor + length / tempo)
        timing.append({"start": cursor, "end": end, "speech_end": speech_end})
        file_rows.append(f"file '{final}'")
        for suffix in ("_raw.wav", "_clean.wav"):
            (directory / f"{base}{suffix}").unlink(missing_ok=True)
        cursor = end
    write(directory / "narration.ffconcat", "\n".join(file_rows) + "\n")
    ffmpeg(directory, "-f", "concat", "-safe", 1, "-i", "narration.ffconcat", "-af",
           "acompressor=threshold=0.18:ratio=2,loudnorm=I=-14:TP=-1.5:LRA=8",
           "-ar", SAMPLE_RATE, "-ac", 1, "audio/vo.wav")
    dump(directory / "timing.json", timing)
    maximum = 2 if brief["format"] == "short" else 6
    dump(directory / "shotlist.json", timed_shots(lines, timing, maximum))
    align_words(directory, lines, timing, "ta" if tamil else "en")


def normalized_token(value):
    cleaned = unicodedata.normalize("NFC", value).casefold()
    return "".join(letter for letter in cleaned if unicodedata.category(letter)[0] in "LMN")


def align_words(directory, lines, timing, language):
    path = directory / "audio/alignment.json"
    model_path = os.environ.get("AI_STUDIO_WHISPER_MODEL")
    if not model_path:
        path.unlink(missing_ok=True)
        return
    if not Path(model_path).is_dir():
        raise RuntimeError("AI_STUDIO_WHISPER_MODEL must point to an existing local CTranslate2 model directory.")
    try:
        import numpy as np
        from faster_whisper import WhisperModel
    except ImportError as error:
        raise RuntimeError("Install faster-whisper to use the configured local caption model.") from error
    model = WhisperModel(
        model_path, device="cpu", compute_type="int8", local_files_only=True,
        cpu_threads=min(4, os.cpu_count() or 1),
    )
    pcm = ffmpeg(directory, "-i", "audio/vo.wav", "-vn", "-ac", 1, "-ar", 16000,
                 "-c:a", "pcm_f32le", "-f", "f32le", "-")
    segments, _ = model.transcribe(
        np.frombuffer(pcm.stdout, dtype="<f4"), language=language, word_timestamps=True, beam_size=3,
        vad_filter=False, condition_on_previous_text=False,
    )
    recognized = [word for segment in segments for word in segment.words or () if normalized_token(word.word)]
    recorded = []
    for line, span in zip(lines, timing, strict=True):
        intended = [normalized_token(word) for word in line["vo"].split()]
        local = [word for word in recognized if span["start"] <= (word.start + word.end) / 2 < span["end"]]
        actual = [normalized_token(word.word) for word in local]
        matches = SequenceMatcher(None, intended, actual, autojunk=False).get_matching_blocks()
        anchors = {}
        if sum(block.size for block in matches) >= 0.50 * len(intended):
            for i, j, count in matches:
                for delta in range(count):
                    spoken = local[j + delta]
                    start = max(span["start"], spoken.start)
                    end = min(span["end"], spoken.end)
                    if end > start:
                        anchors[str(i + delta)] = [start, end]
        recorded.append(anchors)
    dump(path, {"language": language, "lines": recorded})


def spoken_text(line, language):
    if language == "en":
        return line.get("caption_en") or line.get("english_caption") or line.get("caption") or line["vo"]
    return line.get("caption_ta") or line["vo"]


def caption_groups(value, short):
    words = value.split()
    groups, group = [], []
    for word in words:
        matched = group + [word]
        if group and ((short and len(matched) > 3) or len(wrapped(" ".join(matched))) > 2):
            groups.append(group)
            group = []
        group.append(word)
    if group:
        groups.append(group)
    return groups


def caption_cues(directory, language, short=False):
    alignment_path = directory / "audio/alignment.json"
    recorded = load(alignment_path) if alignment_path.exists() else {}
    aligned = recorded.get("lines", []) if recorded.get("language") == language else []
    cues = []
    for index, (line, span) in enumerate(zip(beats(directory), load(directory / "timing.json"), strict=True)):
        text = spoken_text(line, language)
        groups = caption_groups(text, short)
        anchors = aligned[index] if index < len(aligned) and text == line["vo"] else {}
        word_count = sum(map(len, groups))
        cursor = 0
        for group in groups:
            start, finish = span["start"], span["speech_end"]
            speech = finish - start
            first, following = cursor, cursor + len(group)
            beginning = anchors.get(str(first), [start + speech * first / word_count])[0]
            end = anchors.get(str(following - 1), [None, start + speech * following / word_count])[1]
            floor = cues[-1][1] if cues else start
            beginning = min(max(floor, beginning), max(floor, span["end"] - 0.02))
            end = min(span["end"], max(beginning + 0.02, end))
            if end > beginning:
                cues.append((beginning, end, " ".join(group)))
            cursor = following
    return cues


def wrapped(value):
    return textwrap.wrap(value, width=42, break_on_hyphens=False)


def timestamp(seconds, separator=","):
    milliseconds = round(seconds * 1000)
    whole, fraction = divmod(milliseconds, 1000)
    minutes, second = divmod(whole, 60)
    hour, minute = divmod(minutes, 60)
    return f"{hour:02}:{minute:02}:{second:02}{separator}{fraction:03}"


def captions(directory, brief):
    languages = ["ta", "en"] if brief["language"] == "bilingual" else [brief["language"]]
    for language in languages:
        entries = [
            f"{index}\n{timestamp(start)} --> {timestamp(end)}\n"
            + "\n".join(wrapped(value))
            for index, (start, end, value) in enumerate(caption_cues(directory, language), 1)
        ]
        write(directory / f"captions_{language}.srt", "\n\n".join(entries) + "\n")
        transcript = "\n\n".join(spoken_text(line, language) for line in beats(directory))
        write(directory / f"transcript_{language}.txt", transcript + "\n")
        if language == languages[0]:
            write(directory / "transcript.txt", transcript + "\n")
    if "ta" in languages:
        romanized = [line.get("tanglish", "") for line in beats(directory)]
        if any(romanized):
            write(directory / "script_tanglish.md", "# Tamil narration in Latin script\n\n"
                  + "\n\n".join(romanized) + "\n")


def visuals(directory, brief):
    plan = script(directory)
    style = motion.style_name(plan.get("style") or brief.get("style"))
    colors = motion.PALETTES[style]
    prompts, assets = directory / "prompts", directory / "visuals"
    prompts.mkdir(exist_ok=True)
    assets.mkdir(exist_ok=True)
    for shot in load(directory / "shotlist.json"):
        prompt = shot["prompt"]
        write(prompts / f"{shot['id']}.txt", (
            f"{style} style, palette {', '.join(colors)}, actual type from the editor.\n"
            f"{prompt}\n"
        ))
        write(assets / f"{shot['id']}.svg", motion.key_art_svg(shot, colors))


def assembly(directory, brief):
    duration = float(brief["duration"])
    width, height = resolution(brief)
    size = (width // 2, height // 2)
    short = brief["format"] == "short"
    language = "en" if brief["language"] == "bilingual" else brief["language"]
    plan = script(directory)
    style = motion.style_name(plan.get("style") or brief.get("style"))
    shots = load(directory / "shotlist.json")
    cues = caption_cues(directory, language, short=True) if short else []
    edit = directory / "edit"
    edit.mkdir(exist_ok=True)
    encoder = "libx264"
    if brief.get("gpu") and os.environ.get("AI_STUDIO_GPU_ENCODER") in {"h264_nvenc", "h264_qsv", "h264_amf"}:
        encoder = os.environ["AI_STUDIO_GPU_ENCODER"]
    encoding = ["-preset", "veryfast", "-crf", "18"] if encoder == "libx264" else ["-b:v", "10M"]
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-video_size", f"{size[0]}x{size[1]}", "-framerate", str(FPS), "-i", "-", "-an",
        "-vf", f"scale={width}:{height}:flags=lanczos", "-c:v", encoder, *encoding,
        "-pix_fmt", "yuv420p", "edit/visuals.work.mp4",
    ]
    dump(edit / "assembly-command.json", command)
    write(edit / "README.md", (
        "# Local edit\n\nThe source frames are made by AI Studio's motion renderer from "
        "`shotlist.json`, `timing.json` and `visuals/`. Re-run the assembly, captions and "
        "sound stages to regenerate the edit. The stored FFmpeg command receives frames on stdin.\n"
    ))
    scene = motion.Scene(size, style)
    shot_index = cue_index = 0
    with (edit / "encode.log").open("wb") as log:
        with subprocess.Popen(command, cwd=directory, stdin=subprocess.PIPE, stderr=log) as process:
            try:
                for frame in range(round(duration * FPS)):
                    seconds = frame / FPS
                    while shot_index + 1 < len(shots) and shots[shot_index]["end"] <= seconds:
                        shot_index += 1
                    while cue_index + 1 < len(cues) and cues[cue_index][1] <= seconds:
                        cue_index += 1
                    cue = cues[cue_index][2] if cues and cues[cue_index][0] <= seconds < cues[cue_index][1] else ""
                    shot = shots[shot_index]
                    picture = scene.frame(shot, seconds - shot["start"], seconds / duration, cue, language)
                    process.stdin.write(picture.tobytes())
                process.stdin.close()
            except BrokenPipeError:
                process.wait()
            except BaseException:
                process.kill()
                raise
            if process.wait():
                details = (edit / "encode.log").read_text(encoding="utf-8", errors="replace")
                raise RuntimeError(f"Video encoder failed: {details[-1800:]}")
    (edit / "visuals.work.mp4").replace(edit / "visuals.mp4")


def effects_track(path, duration, timing):
    frames = int(duration * SAMPLE_RATE)
    count = int(0.085 * SAMPLE_RATE)
    tick = struct.pack(
        f"<{count}h",
        *(round(620 * math.sin(2764 * i / SAMPLE_RATE) * math.exp(-44 * i / SAMPLE_RATE))
          for i in range(count)),
    )
    silence = bytes(SAMPLE_RATE * 2)
    with wave.open(str(path), "wb") as track:
        track.setnchannels(1)
        track.setsampwidth(2)
        track.setframerate(SAMPLE_RATE)
        cursor = 0
        positions = [round(span["start"] * SAMPLE_RATE) for span in timing[1:]] + [frames]
        for position in positions:
            while position > cursor:
                count = min(position - cursor, SAMPLE_RATE)
                track.writeframesraw(silence[:count * 2])
                cursor += count
            if position < frames and frames - cursor > len(tick) // 2:
                track.writeframesraw(tick)
                cursor += len(tick) // 2


def sound(directory, brief):
    duration = float(brief["duration"])
    timing = load(directory / "timing.json")
    effects_track(directory / "edit/effects.work.wav", duration, timing)
    theme = (
        "0.025*sin(691.1504*t)*(0.55+0.45*sin(3*t))"
        "+0.018*sin(1036.7256*t)*(0.6+0.4*cos(1.5*t))"
    )
    write(directory / "audio/music.txt", (
        "Orbital room tone and transition accents\n"
        "Synthesized locally from original mathematical waveforms by AI Studio. "
        "The contributed synthesized audio is dedicated to the public domain under CC0 1.0. "
        "No samples or third-party recordings were used.\n"
        "https://creativecommons.org/publicdomain/zero/1.0/\n"
    ))
    ffmpeg(directory, "-i", "audio/vo.wav", "-f", "lavfi", "-i",
           f"aevalsrc=exprs='{theme}':sample_rate={SAMPLE_RATE}:duration={duration:.5f}",
           "-i", "edit/effects.work.wav",
           "-filter_complex", "[1:a]volume=0.50[bed];[0:a][bed][2:a]amix=inputs=3:normalize=0:"
           "duration=first,acompressor=threshold=0.12:ratio=3:attack=5:release=90:makeup=1.7[a]",
           "-map", "[a]", "-c:a", "pcm_s24le", "-ar", SAMPLE_RATE, "edit/mix.work.wav")
    stats = loudness(directory, "edit/mix.work.wav")
    loudnorm = (
        "loudnorm=I=-14:TP=-1.5:LRA=8:linear=true"
        f":measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:measured_LRA={stats['input_lra']}"
        f":measured_thresh={stats['input_thresh']}:offset={stats['target_offset']}"
    )
    ffmpeg(directory, "-i", "edit/visuals.mp4", "-i", "edit/mix.work.wav",
           "-map", "0:v:0", "-map", "1:a:0", "-af", loudnorm,
           "-c:v", "copy", "-c:a", "aac", "-b:a", "320k",
           "-ar", SAMPLE_RATE, "-t", f"{duration:.6f}", "-movflags", "+faststart", "final.work.mp4")
    (directory / "edit/mix.work.wav").unlink(missing_ok=True)
    (directory / "edit/effects.work.wav").unlink(missing_ok=True)
    (directory / "final.work.mp4").replace(directory / "final.mp4")
    alias(directory / "final.mp4", directory / "video.mp4")


def thumbnails(directory, brief):
    if brief.get("imported"):
        info = probe(directory, "final.mp4")
        duration = float(info["format"]["duration"])
        for variant, fraction in zip("ABC", (0.15, 0.42, 0.73), strict=True):
            ffmpeg(directory, "-ss", f"{duration * fraction:.4f}", "-i", "final.mp4",
                   "-vf", "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2",
                   "-frames:v", 1, "-threads", 1, f"thumbnail_{variant}.png")
            path = directory / f"thumbnail_{variant}.png"
            if path.stat().st_size >= 2_000_000:
                with Image.open(path) as image:
                    reduced = image.convert("RGB").quantize(colors=255)
                reduced.save(path, optimize=True)
        return
    data = script(directory)
    style = motion.style_name(data.get("style") or brief.get("style"))
    scene = motion.Scene((1280, 720), style)
    shots = load(directory / "shotlist.json")
    primary = motion.motif_name(shots[0]["motif"], style)
    for index, (variant, label) in enumerate(zip("ABC", data["metadata"]["thumbnail_text"], strict=True)):
        image = scene.canvas.copy()
        draw = ImageDraw.Draw(image)
        accent_variants = (scene.accent, scene.secondary, scene.paper)
        draw.rectangle((0, 0, 17, scene.height), fill=accent_variants[index])
        if index == 1:
            scene.draw_motif(draw, primary, 345, 362, 248, 0.3, 2)
            left, upper = 674, 214
        else:
            scene.draw_motif(draw, primary, 905, 350, 245, index * 0.4, index * 2)
            left, upper = 91, 209 if index == 0 else 255
        tamil = any("\u0b80" <= char <= "\u0bff" for char in label)
        face = motion.font(100 if tamil else 113, tamil)
        lines = motion.label_wrap(draw, label.strip(), 505, face)
        if len(lines) > 3:
            face = motion.font(84, tamil)
            lines = motion.label_wrap(draw, label.strip(), 505, face)
        draw.rounded_rectangle((left, upper - 30, left + 62, upper - 22),
                               radius=3, fill=accent_variants[index])
        draw.multiline_text((left, upper), "\n".join(lines), font=face, fill=scene.paper,
                            spacing=-5, stroke_width=1, stroke_fill=scene.base)
        image.save(directory / f"thumbnail_{variant}.png", optimize=True)


def chapter_time(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


def chapters(directory, brief, labels):
    duration = float(brief["duration"])
    if brief["format"] == "short" or duration < 30 or len(labels) < 3:
        return []
    if not (directory / "shotlist.json").exists():
        return []
    count = min(len(labels), 6, int(duration // 10))
    shots = load(directory / "shotlist.json")
    positions = sorted(set(int(shot["start"]) for shot in shots))
    marks = [0]
    for index in range(1, count):
        candidates = [x for x in positions if marks[-1] + 10 <= x <= duration - (count - index) * 10]
        if not candidates:
            return []
        marks.append(min(candidates, key=lambda x: abs(x - duration * index / count)))
    return [f"{chapter_time(position)} {label}" for position, label in zip(marks, labels)]


def metadata(directory, brief):
    imported = brief.get("imported")
    title = " ".join(str(brief["title"]).split())
    if imported:
        if not title:
            title = "Imported video"
        info = probe(directory, "final.mp4")
        stream = next(stream for stream in info["streams"] if stream["codec_type"] == "video")
        source_metadata = {
            "titles": [title[:60]], "description": title[:1000], "category_id": "22",
            "tags": list(dict.fromkeys(re.findall(r"[^\W_]+", title)[:15])) or [title[:60]],
            "hashtags": [], "pinned_comment": "", "chapter_labels": [],
        }
        format_name = "short" if stream["height"] > stream["width"] and float(info["format"]["duration"]) <= 30 else "long"
    else:
        source_metadata = script(directory)["metadata"]
        format_name = brief["format"]
    sources = load(directory / "research.json") if (directory / "research.json").exists() else []
    links = [source["url"] for source in sources]
    chapter_rows = chapters(directory, brief, source_metadata.get("chapter_labels", []))
    caption_files = [path.name for path in sorted(directory.glob("captions_*.srt"))]
    is_synthetic = brief.get("synthetic_content", False) is True
    made_for_kids = brief.get("made_for_kids", False) is True
    description = [source_metadata["description"].strip()]
    if chapter_rows:
        description.append("Chapters\n" + "\n".join(chapter_rows))
    if links:
        description.append("Sources\n" + "\n".join(links))
    if not imported:
        description.append("Music and sound: original locally synthesized audio (CC0 1.0).")
        description.append("Illustrated motion graphics and computer-generated narration.")
    hashtags = [
        value for value in source_metadata.get("hashtags", [])[:3]
        if isinstance(value, str) and re.fullmatch(r"#[\w]+", value)
    ]
    if hashtags:
        description.append(" ".join(hashtags))
    titles = source_metadata["titles"]
    metadata_title = titles[0]
    if format_name == "short":
        candidate = " ".join([metadata_title, *hashtags[:2]])
        if len(candidate) <= 60:
            metadata_title = candidate
    value = {
        "title": metadata_title, "title_options": titles, "description": "\n\n".join(description),
        "tags": source_metadata["tags"], "category_id": source_metadata["category_id"],
        "language": brief["language"], "synthetic_content": is_synthetic, "made_for_kids": made_for_kids,
        "format": format_name, "captions": caption_files, "chapters": chapter_rows,
        "pinned_comment": source_metadata.get("pinned_comment", ""),
        "playlist": None, "end_screen_video": None, "related_video": None,
    }
    dump(directory / "metadata.json", value)
    options = "\n".join(f"{index}. {option}" for index, option in enumerate(titles, 1))
    write(directory / "metadata.md", (
        f"# YouTube metadata\n\nSelected title: **{value['title']}**\n\n"
        f"## Title options\n\n{options}\n\n## Description\n\n{value['description']}\n\n"
        f"## Tags\n\n{', '.join(value['tags'])}\n\n"
        f"Category ID — {value['category_id']}\n\nLanguage — {value['language']}\n\n"
        f"Caption tracks — {', '.join(caption_files) or 'none'}\n\n"
        f"Altered or synthetic content — {'yes' if is_synthetic else 'review before publishing'}\n\n"
        f"Made for kids — {'yes' if made_for_kids else 'review before publishing'}\n\n"
        f"Pinned comment — {value['pinned_comment'] or 'choose in YouTube Studio'}\n"
    ))
    write(directory / "upload_checklist.md", (
        "# Upload review\n\n"
        "- [ ] Watch the final cut and review narration, caption timing, and thumbnail legibility.\n"
        "- [ ] Confirm rights to all assets and that the edit differs from recent uploads.\n"
        "- [ ] Verify child-directed audience settings.\n"
        "- [ ] Confirm the altered or synthetic disclosure. Set it when realistic content fits YouTube's policy.\n"
        "- [ ] Choose publishing time, playlist, related Shorts video, and end-screen links in YouTube Studio.\n"
        "- [ ] Review thumbnail testing eligibility in YouTube Studio.\n"
        "- [ ] Record CTR and retention at 48 hours and seven days.\n"
    ))


def probe(directory, name):
    result = execute(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", name], directory)
    return json.loads(result.stdout)


def inspect_import(directory, brief):
    if not (directory / "original.mp4").exists():
        raise FileNotFoundError("The imported MP4 is missing from the job directory.")
    info = probe(directory, "original.mp4")
    if "mp4" not in info["format"].get("format_name", "").split(","):
        raise ValueError("The imported file is not an MP4-family container.")
    if not any(stream["codec_type"] == "video" and not stream.get("disposition", {}).get("attached_pic")
               for stream in info["streams"]):
        raise ValueError("The imported MP4 has no video stream.")
    duration = float(info["format"].get("duration", 0))
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("The imported MP4 has no usable duration.")
    brief_path = directory / "brief.json"
    stored = load(brief_path)
    stored["duration"] = duration
    video = next(stream for stream in info["streams"] if stream["codec_type"] == "video")
    stored["width"], stored["height"] = video["width"], video["height"]
    stored["format"] = "short" if video["height"] > video["width"] and duration <= 30 else "long"
    dump(brief_path, stored)
    dump(directory / "import_probe.json", info)
    alias(directory / "original.mp4", directory / "final.mp4")
    alias(directory / "final.mp4", directory / "video.mp4")


def loudness(directory, path):
    result = execute(
        ["ffmpeg", "-nostats", "-hide_banner", "-i", path, "-vn", "-af",
         "loudnorm=I=-14:TP=-1.5:LRA=8:print_format=json", "-f", "null", "-"],
        directory,
    )
    matched = re.search(r'\{\s*"input_i".*?\}', result.stderr.decode("utf-8", "replace"), re.S)
    if not matched:
        raise ValueError("Could not measure output audio.")
    return json.loads(matched.group(0))


def quality(directory, brief):
    imported = brief.get("imported")
    info = probe(directory, "final.mp4")
    stream = next((row for row in info["streams"] if row["codec_type"] == "video"), None)
    soundtrack = next((row for row in info["streams"] if row["codec_type"] == "audio"), None)
    if not stream or (not soundtrack and not imported):
        raise ValueError("Final video stream or generated audio stream is missing.")
    duration = float(info["format"]["duration"])
    if not imported:
        width, height = resolution(brief)
        if (stream["width"], stream["height"]) != (width, height):
            raise ValueError("Video dimensions differ from the brief.")
        if abs(duration - float(brief["duration"])) > 0.1:
            raise ValueError("Video duration differs from the brief by more than 0.1s.")
        caption_languages = ["ta", "en"] if brief["language"] == "bilingual" else [brief["language"]]
        for lang in caption_languages:
            cues = caption_cues(directory, lang)
            if not cues or any(not 0 <= start < end <= duration + 0.05 for start, end, _ in cues):
                raise ValueError(f"Invalid {lang} caption range.")
    loudness_text = "No audio stream in source." if not soundtrack else "Audio measured."
    if soundtrack:
        values = loudness(directory, "final.mp4")
        integrated, peak = float(values["input_i"]), float(values["input_tp"])
        if not imported and (not -15.1 <= integrated <= -12.9 or peak >= 0):
            raise ValueError(f"Output loudness outside QA range: {integrated:.2f} LUFS, {peak:.2f} dBTP.")
        loudness_text = f"Integrated audio {integrated:.2f} LUFS, true peak {peak:.2f} dBTP."
    for variant in "ABC":
        path = directory / f"thumbnail_{variant}.png"
        with Image.open(path) as image:
            if image.size != (1280, 720) or path.stat().st_size >= 2_000_000:
                raise ValueError(f"Thumbnail {variant} exceeds the size requirements.")
            image.verify()
    alignment_file = directory / "audio/alignment.json"
    alignment_note = "Caption cue boundaries use the script and measured narration line lengths."
    if alignment_file.exists():
        matched_lines = load(alignment_file)["lines"]
        anchors = sum(map(len, matched_lines))
        alignment_note += f" Faster Whisper provided {anchors} confirmed word timing anchors."
    write(directory / "qa_report.md", (
        f"# Video checks\n\n{stream['width']}×{stream['height']}. Duration {duration:.3f}s. "
        f"Codec {stream['codec_name']}. {loudness_text}\n\n"
        "Three 1280×720 PNG thumbnails verified below 2 MB.\n\n"
        + ("Source video retained as uploaded. Caption tracks were not inferred for existing media.\n\n"
           if imported else f"Caption cue range and final dimensions validated. {alignment_note}\n\n")
        + "Editorial review is pending for pronunciation, visual continuity, claims, and title promise.\n"
    ))


def package(directory, brief):
    top_level = {
        "brief.json", "angle.md", "sources.md", "style_bible.md", "script.md", "script_tanglish.md",
        "shotlist.json", "script.json", "timing.json", "metadata.md", "metadata.json",
        "upload_checklist.md", "qa_report.md", "final.mp4", "transcript.txt", "analytics_log.md",
        "narration.ffconcat",
    }
    write(directory / "analytics_log.md", (
        "# Video analytics\n\n"
        "| Review | Impressions CTR | Average view duration | Retention dips | Shorts viewed vs swiped | Changes |\n"
        "| --- | --- | --- | --- | --- | --- |\n| 48 hours | | | | | |\n| 7 days | | | | | |\n"
    ))
    temporary = directory / "package.work.zip"
    with ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=3) as result:
        for file in sorted(directory.iterdir()):
            if file.is_file() and (file.name in top_level or file.name.startswith(
                    ("captions_", "transcript_", "thumbnail_"))):
                result.write(file, file.name)
        for name in ("audio", "prompts", "visuals", "edit"):
            for file in sorted((directory / name).glob("*")):
                if file.is_file() and file.suffix not in {".log", ".mp4"}:
                    result.write(file, str(file.relative_to(directory)).replace("\\", "/"))
    temporary.replace(directory / "package.zip")


def run_stage(stage, directory, brief, *, key=None, free_tier_confirmed=False):
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    if stage in {"research", "angle", "script"}:
        try:
            from .research import run_research_stage
        except ImportError:
            from research import run_research_stage
        run_research_stage(stage, directory, brief, key=key, free_tier_confirmed=free_tier_confirmed)
        return
    handlers = {
        "brief": remember_brief, "shots": storyboard, "voiceover": narration, "visuals": visuals,
        "assembly": assembly, "captions": captions, "sound": sound, "thumbnails": thumbnails,
        "metadata": metadata, "qa": quality, "package": package,
    }
    handlers[stage](directory, brief)


def run_import_stage(stage, directory, brief):
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    imported = {**brief, "imported": True}
    handlers = {
        "brief": remember_brief, "import": inspect_import, "thumbnails": thumbnails,
        "metadata": metadata, "qa": quality, "package": package,
    }
    handlers[stage](directory, imported)
