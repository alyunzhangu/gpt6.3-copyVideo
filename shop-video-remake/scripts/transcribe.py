#!/usr/bin/env python3
"""Offline word timestamps and draft subtitles for a local short video."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

from workflow import binpath

CACHE = Path.home() / ".cache"
GUIDE = "请用 --python 和 --model 指定本地识别环境及模型，或改用视频理解。"


def engine(args):
    model = Path(args.model).expanduser() if args.model else None
    mlx = model or CACHE / "meeting-asr-models/whisper-turbo"
    has_mlx = (mlx/"config.json").is_file() and any(
        (mlx/name).is_file() for name in ("weights.safetensors", "weights.npz"))
    backend = args.backend
    if backend == "auto":
        backend = "mlx" if has_mlx else "faster"
    if backend == "mlx":
        if not has_mlx:
            raise ValueError("缺少 MLX 模型。" + GUIDE)
        return backend, str(mlx.resolve()), "mlx_whisper", CACHE/"meeting-asr-venv/bin/python"
    if not model:
        hub = Path(os.getenv("HF_HUB_CACHE", Path(os.getenv("HF_HOME", CACHE/"huggingface"))/"hub"))
        model = next((p.parent for size in ("medium", "small", "base", "tiny")
                      for p in hub.glob(f"models--Systran--faster-whisper-{size}/snapshots/*/model.bin")
                      if p.is_file()), None)
    if not model or not (model/"model.bin").is_file():
        raise ValueError("缺少 faster-whisper 本地模型目录。" + GUIDE)
    return backend, str(model.resolve()), "faster_whisper", CACHE/"standalone-video-replication/asr/venv/bin/python"


def recognize(backend, model, audio, lang, prompt):
    opts = dict(language=lang, word_timestamps=True, condition_on_previous_text=False,
                initial_prompt=prompt)
    if backend == "mlx":
        import mlx_whisper
        result = mlx_whisper.transcribe(audio, path_or_hf_repo=model, **opts)
        return result["language"], [seg.get("words", []) for seg in result["segments"]]
    from faster_whisper import WhisperModel
    m = WhisperModel(model, device="cpu", compute_type="int8", local_files_only=True)
    segments, info = m.transcribe(audio, **opts)
    return info.language, [[dict(word=w.word, start=w.start, end=w.end)
                            for w in seg.words or []] for seg in segments]


def captions(words):
    """Break on speech pauses and punctuation, counting wide glyphs twice."""
    cues = []
    text = ""
    start = end = 0.0
    segment = None
    for w in words:
        t = w["word"]
        width = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text+t)
        decimal = re.search(r"\d[.,]$", text) and t[:1].isdigit()
        boundary = w["segment"] != segment or re.search(r"[。！？；，、.,;:!?…][”’»）)]?$", text)
        if text and not decimal and (w["start"]-end > .45 or width > 34 or w["end"]-start > 3.8
                                     or (end-start >= .7 and boundary)):
            cues.append(dict(start=start, end=end, text=text))
            text = ""
        if not text:
            start = max(w["start"], end)
        text = (text+t).strip()
        end = max(end, w["end"], start+.001)
        segment = w["segment"]
    if text:
        cues.append(dict(start=start, end=end, text=text))
    return cues


def stamp(t):
    seconds, ms = divmod(round(t*1000), 1000)
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes//60:02}:{minutes%60:02}:{seconds:02},{ms:03}"


def main():
    ap = argparse.ArgumentParser(description="本地离线转写，输出 PREFIX.json 和 PREFIX.srt")
    ap.add_argument("video", type=Path)
    ap.add_argument("prefix", type=Path)
    ap.add_argument("--language", default="auto", help="auto、zh-CN、en-US、es-MX 等")
    ap.add_argument("--backend", choices=("auto", "mlx", "faster"), default="auto")
    ap.add_argument("--model", help="已下载的本地模型目录")
    ap.add_argument("--python", help="安装识别包的 Python 可执行文件")
    ap.add_argument("--prompt", help="可选识别提示，例如商品名及地名")
    a = ap.parse_args()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    src = a.video.expanduser().resolve(strict=True)
    if not src.is_file():
        raise ValueError("请提供本地音视频文件。")
    backend, model, module, default_python = engine(a)
    if not os.getenv("_SHOP_ASR_WORKER") and (a.python or not importlib.util.find_spec(module)):
        py = Path(a.python).expanduser() if a.python else default_python
        if not py.is_file():
            raise ValueError(f"缺少 {module} 运行环境。" + GUIDE)
        os.environ["_SHOP_ASR_WORKER"] = "1"
        os.execv(str(py), [str(py), "-B", __file__, *sys.argv[1:]])
    if not importlib.util.find_spec(module):
        raise ValueError(f"当前环境缺少 {module}。" + GUIDE)
    import numpy as np
    raw = subprocess.run([binpath("ffmpeg"), "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                          "-i", str(src), "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True)
    if raw.returncode or not raw.stdout:
        raise ValueError("无法解码音轨，请检查文件或改用视频理解。")
    lang = re.split("[-_]", a.language.lower().strip())[0]
    lang = {"auto": None, "cmn": "zh", "fil": "tl", "iw": "he", "in": "id"}.get(lang, lang)
    audio = np.frombuffer(raw.stdout, dtype="<f4")
    prompt = a.prompt
    if prompt is None and lang == "zh":
        prompt = ("這是一段中文口播，使用繁體中文，保留逗號、句號和問號。"
                  if re.search("[-_](tw|hk|mo|hant)", a.language, re.I)
                  else "这是一段普通话口播，使用简体中文，保留逗号、句号和问号。")
    detected, segments = recognize(backend, model, audio, lang, prompt)
    words = [dict(segment=i, word=w["word"], start=round(float(w["start"]), 3),
                  end=round(float(w["end"]), 3))
             for i, seg in enumerate(segments) for w in seg if w["word"].strip()]
    if not words:
        raise ValueError("未识别出有效语音，请用视频理解核对。")
    cues = captions(words)
    result = dict(backend=backend, language=detected, duration=len(audio)/16000, words=words, cues=cues)
    prefix = a.prefix.expanduser()
    prefix.parent.mkdir(parents=True, exist_ok=True)
    out, sub = (Path(str(prefix)+ext) for ext in (".json", ".srt"))
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    sub.write_text("".join(f"{i}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}\n\n"
                           for i, c in enumerate(cues, 1)), encoding="utf-8")
    print(f"{backend} / {detected} / {len(cues)} 条字幕", out, sub)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ImportError, RuntimeError, KeyError) as exc:
        sys.exit(str(exc).splitlines()[0])
