#!/usr/bin/env python3
"""Render a frame-timed job from local clips. No uploads or provider calls."""
import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile


def executable(name):
    home = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")
    explicit = os.environ.get(name.upper())
    path = (shutil.which(os.path.expanduser(explicit)) if explicit else
            shutil.which(name) or shutil.which(name, path=str(home/"runtime/drama-commerce/bin")))
    if not path:
        raise ValueError(f"{name} unavailable. Add FFmpeg and ffprobe to PATH.")
    return str(Path(path).resolve())


def run(args, cwd=None):
    result = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                            encoding="utf-8", errors="replace")
    if result.returncode:
        raise ValueError(f"{Path(args[0]).name} failed: {result.stderr[-1800:]}")
    return result


def ff(*args, cwd=None):
    return run([executable("ffmpeg"), "-nostdin", "-nostats", "-v", "error",
                "-xerror", "-y", *args], cwd)


def probe(path):
    cmd = [executable("ffprobe"), "-v", "error", "-protocol_whitelist", "file", "-of", "json"]
    data = json.loads(run([*cmd, "-show_streams", "-show_format", path]).stdout)
    info = {k: next((s for s in data["streams"] if s["codec_type"] == k), {}) for k in ("video", "audio")}
    if info["video"] and not info["video"].get("nb_frames"):
        count = run([*cmd, "-select_streams", "v:0", "-count_frames", "-show_entries",
                     "stream=nb_read_frames", path])
        info["video"]["nb_frames"] = json.loads(count.stdout)["streams"][0]["nb_read_frames"]
    for stream in info.values():
        if stream and "duration" not in stream:
            stream["duration"] = data["format"]["duration"]
    return info


def number(value):
    if type(value) is not int or value < 0:
        raise ValueError(f"Expected nonnegative integer frame or ID, got {value!r}")
    return value


def timeline(job, cuts):
    fps = Fraction(str(job["fps"]))
    if fps <= 0 or not job["segments"]:
        raise ValueError("Empty job or invalid fps")
    position, ids, rows = 0, set(), []
    for seg in job["segments"]:
        ident = str(number(seg["id"]))
        if ident in ids or number(seg["start"]) != position or number(seg["end"]) <= position:
            raise ValueError(f"Duplicate id, gap, overlap or empty range at s{ident}")
        ids.add(ident)
        # Round boundaries, not durations, so fractional source FPS cannot accumulate drift.
        start, stop = (round(number(seg[k])*30/fps) for k in ("start", "end"))
        if start == stop:
            raise ValueError(f"s{ident} has no frames at 30 fps")
        rows.append((ident, stop-start))
        position = seg["end"]
    if position != number(job["frames"]) or set(cuts)-ids:
        raise ValueError("Timeline length or cuts.json IDs disagree with job")
    return rows


def picture(parts, total, target):
    if not parts or any(len(p) != 3 for p in parts):
        raise ValueError("Each cut must be [in_frame, out_frame, output_count]")
    if sum(number(p[2]) for p in parts) != target:
        raise ValueError(f"Cuts must add up to {target} output frames")
    graph = []
    if len(parts) > 1:
        graph.append(f"[0:v:0]split={len(parts)}"+''.join(f"[src{i}]" for i in range(len(parts))))
    for i, (a, b, n) in enumerate(parts):
        if not (number(a) < number(b) <= total and n):
            raise ValueError(f"Invalid cut {a},{b},{n} for {total} input frames")
        src = f"[src{i}]" if len(parts) > 1 else "[0:v:0]"
        graph.append(f"{src}trim=start_frame={a}:end_frame={b},settb=AVTB,"
                     f"setpts=N*1000000*{n}/(30*{b-a}),tpad=stop_mode=clone:stop_duration=1,"
                     f"fps=30,trim=end_frame={n},settb=1/30,setpts=N[v{i}]")
    graph.append(''.join(f"[v{i}]" for i in range(len(parts))) +
                 f"concat=n={len(parts)}:v=1:a=0,settb=1/30,setpts=N,"
                 "scale=720:1280:force_original_aspect_ratio=increase:flags=lanczos,"
                 "crop=720:1280,setsar=1,format=yuv420p[video]")
    return graph


def level(path):
    report = ff("-v", "info", "-protocol_whitelist", "file", "-i", path, "-map", "0:a:0",
                "-af", "loudnorm=I=-16:LRA=9:TP=-1.5:print_format=json", "-f", "null", "-").stderr
    val = float(json.loads(report[report.rfind("{"):report.rfind("}")+1])["input_i"])
    if not math.isfinite(val):
        # Loudness analysis needs at least one 400 ms block.
        return 0.0
    return min(18.0, -16.0-val)


def render(root, temp, ident, n, cuts):
    video = root/f"clips/s{ident}.mp4"
    wav = root/f"audio/s{ident}.wav"
    streams = probe(video)
    source = wav if wav.exists() else video
    audio = probe(wav)["audio"] if wav.exists() else streams["audio"]
    if not audio:
        raise ValueError(f"s{ident} lacks audio. Provide {wav}.")
    total = int(streams["video"]["nb_frames"])
    graph = picture(cuts.get(ident, [[0, total, n]]), total, n)
    seconds = n / 30
    speed = float(audio["duration"])/seconds
    if not math.isfinite(speed) or speed <= 0:
        raise ValueError(f"Invalid audio duration in {source.name}")
    filters = []
    while speed > 2 or speed < .5:
        step = 2 if speed > 2 else .5
        filters.append(f"atempo={step}")
        speed /= step
    if abs(speed-1) > .00001:
        filters.append(f"atempo={speed:.9f}")
    gain = level(source)
    filters += [f"volume={gain:.2f}dB", "alimiter=limit=0.88:attack=3:release=60:level=false:latency=true",
                "apad", f"atrim=end_sample={n*1600}", "afade=t=in:d=0.006",
                f"afade=t=out:st={seconds-.014:.8f}:d=0.014", "asetpts=N/SR/TB[audio]"]
    graph.append(f"[{int(wav.exists())}:a:0]aresample=48000,aformat=sample_fmts=fltp:"
                 "channel_layouts=stereo,highpass=f=65," + ",".join(filters))
    inputs = ["-protocol_whitelist", "file", "-i", video]
    if wav.exists():
        inputs += ["-protocol_whitelist", "file", "-i", wav]
    dest = temp/f"s{ident}.mov"
    ff(*inputs, "-filter_complex", ";".join(graph), "-map", "[video]", "-map", "[audio]",
       "-map_metadata", "-1", "-c:v", "libx264", "-preset", "fast", "-crf", "15",
       "-g", "60", "-r", "30", "-c:a", "pcm_s16le", "-movie_timescale", "48000", dest)
    if int(probe(dest)["video"]["nb_frames"]) != n:
        raise ValueError(f"s{ident}: frame count mismatch")
    return {"clip": dest.name, "frames": n, "audio": source.name, "gain_db": round(gain, 2)}


def subtitle_track(path, temp, duration):
    text = path.read_text(encoding="utf-8-sig").strip()
    ts = r"(\d+):([0-5]\d):([0-5]\d)[,.](\d{3})"
    prev = 0
    for block in re.split(r"\n[ \t]*\n+", text):
        entry = re.fullmatch(r"(?:\d+\s*\n)?" + ts + r"\s*-->\s*" + ts + r"[ \t]*\n(.+)", block.strip(), re.S)
        if not entry or not entry[9].strip():
            raise ValueError(f"Invalid SRT near {block[:58]!r}")
        a, b = [sum(int(entry[i+j])*v for j,v in enumerate((3600,60,1,.001))) for i in (1,5)]
        if a < prev or not a < b <= duration+.001:
            raise ValueError(f"Overlapping or out-of-range cue {a}–{b}")
        prev = b
    (temp/"captions.srt").write_text(text+"\n", encoding="utf-8")


def burn(temp, lang, font, fontdir):
    system = platform.system()
    if not font and lang.lower().startswith("zh"):
        font = {"Darwin":"Hiragino Sans GB","Windows":"Microsoft YaHei"}.get(system, "Noto Sans CJK SC")
    if font and re.search(r"[^\w \-.]", font):
        raise ValueError("--font expects a font family, not a path")
    style = "Fontsize=14,PrimaryColour=&H00FFFFFF,OutlineColour=&H00090909,Bold=1,Outline=1,Shadow=0,MarginV=76,Alignment=2"
    if font:
        style += ",FontName="+font
    option = ""
    if fontdir:
        if not fontdir.is_dir():
            raise ValueError("Missing --font-dir")
        fonts = temp/"fonts"
        fonts.mkdir()
        for f in fontdir.iterdir():
            if f.is_file() and f.suffix.lower() in {".ttf", ".otf", ".ttc"}:
                shutil.copyfile(f, fonts/f.name)
        option = ":fontsdir=fonts"
    result = ff("-v", "warning", "-i", "clean.mp4", "-vf",
                f"subtitles=captions.srt{option}:force_style='{style}'", "-c:v", "libx264",
                "-preset", "fast", "-crf", "16", "-c:a", "copy", "-movflags", "+faststart",
                "captioned.mp4", cwd=temp)
    if "failed to find any fallback" in result.stderr.lower():
        raise ValueError("Caption font missing glyphs. Set --font and --font-dir.")


def verify(path, frames):
    info = probe(path)
    v, a = info["video"], info["audio"]
    if ((v["width"],v["height"],v["codec_name"],int(v["nb_frames"]),Fraction(v["avg_frame_rate"]))
            != (720,1280,"h264",frames,30) or a["codec_name"] != "aac"
            or any(abs(float(x["duration"])-frames/30) > 1/30 for x in (v,a))):
        raise ValueError(f"Stream validation failed for {path.name}")
    ff("-i", path, "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-")
    return {"file":path.name, "frames":frames, "fps":30, "video":"h264 720x1280",
            "audio":f"aac {a['sample_rate']} Hz {a['channels']}ch", "video_seconds":float(v["duration"]),
            "audio_seconds":float(a["duration"]), "decoded":True}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("job", type=Path)
    ap.add_argument("--srt", type=Path, help="Timed UTF-8 SRT in final output time")
    ap.add_argument("--font", help="Local font family for the subtitle language")
    ap.add_argument("--font-dir", type=Path)
    args = ap.parse_args()
    root = args.job.resolve().parent
    job = json.loads(args.job.read_text(encoding="utf-8-sig"))
    cp = root/"cuts.json"
    cuts = json.loads(cp.read_text(encoding="utf-8-sig")) if cp.exists() else {}
    rows = timeline(job, cuts)
    frames = sum(n for _,n in rows)
    with tempfile.TemporaryDirectory(dir=root, prefix=".edit-") as work:
        temp = Path(work)
        if args.srt:
            subtitle_track(args.srt, temp, frames/30)
        parts = [render(root, temp, ident, n, cuts) for ident,n in rows]
        (temp/"list.txt").write_text(''.join(f"file {p['clip']}\n" for p in parts), encoding="ascii")
        ff("-f", "concat", "-safe", "1", "-i", "list.txt", "-c:v", "copy", "-c:a", "aac",
           "-b:a", "192k", "-movflags", "+faststart", "clean.mp4", cwd=temp)
        outputs = ["clean.mp4"]
        if args.srt:
            burn(temp, job.get("subtitle_language") or job.get("language",""), args.font, args.font_dir)
            outputs += ["captioned.mp4", "captions.srt"]
        report = {"segments":parts, "outputs":[verify(temp/f, frames) for f in outputs if f.endswith(".mp4")]}
        data = json.dumps(report, ensure_ascii=False, indent=2)
        (temp/"verify.json").write_text(data+"\n", encoding="utf-8")
        dest = root/"final"
        dest.mkdir(exist_ok=True)
        for name in outputs + ["verify.json"]:
            os.replace(temp/name, dest/name)
        print(data)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, OSError, ZeroDivisionError, ValueError) as exc:
        raise SystemExit(f"finish: {exc}")
