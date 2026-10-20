import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
from app.config import Settings
from app.errors import AppError


def run_command(args, timeout=180):
    try:
        process = subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True
        )
    except FileNotFoundError:
        raise AppError("MEDIA_TOOL_UNAVAILABLE", "缺少 FFmpeg/FFprobe，请安装运行时依赖", 503) from None
    try:
        stdout, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise AppError("INVALID_MEDIA", "媒体处理超时；未创建可用媒体", 422) from None
    if process.returncode != 0:
        raise AppError("INVALID_MEDIA", "视频损坏、编码不支持或处理失败", 422)
    return stdout


def probe(path: Path, config: Settings):
    if not path.is_file() or not 0 < path.stat().st_size <= config.max_file_bytes:
        raise AppError("INVALID_MEDIA", "视频为空或超过文件大小限制", 422)
    raw = json.loads(
        run_command(
            [
                config.ffprobe_bin,
                "-v",
                "error",
                "-max_alloc",
                "67108864",
                "-protocol_whitelist",
                "file,pipe",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                str(path),
            ],
            30,
        )
    )
    video = next(
        (
            s
            for s in raw.get("streams", [])
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in raw.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not video:
        raise AppError("INVALID_MEDIA", "文件没有可用视频轨", 422)
    start = float(video.get("start_time", raw.get("format", {}).get("start_time", 0)))
    duration = round(float(video.get("duration", raw.get("format", {}).get("duration", 0))) * 1000)
    if not 0 < duration <= config.max_video_duration_ms:
        raise AppError("INVALID_MEDIA", "视频时长为空或超过产品限额", 422)
    if int(video.get("width", 0)) * int(video.get("height", 0)) > 3840 * 2160:
        raise AppError("INVALID_MEDIA", "试点最多支持 4K 视频，请先缩小分辨率", 422)
    return {
        "duration_ms": duration,
        "width": video["width"],
        "height": video["height"],
        "frame_rate": video.get("avg_frame_rate"),
        "video_codec": video.get("codec_name"),
        "has_audio": audio is not None,
        "audio_codec": audio.get("codec_name") if audio else None,
        "sample_rate": audio.get("sample_rate") if audio else None,
        "channels": audio.get("channels") if audio else None,
        "video_start_ms": round(start * 1000),
        "audio_start_ms": round(float(audio.get("start_time", start)) * 1000) if audio else None,
        "subtitle_streams": [s for s in raw["streams"] if s.get("codec_type") == "subtitle"],
        "format": raw.get("format", {}).get("format_name", ""),
        "probe_raw": raw,
    }


def ffmpeg(config, inputs, outputs, timeout=600):
    return run_command(
        [
            config.ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-max_alloc",
            "67108864",
            "-threads",
            "2",
            "-protocol_whitelist",
            "file,pipe",
            *inputs,
            *outputs,
        ],
        timeout,
    )


def prepare(source: Path, directory: Path, info: dict, config: Settings):
    directory.mkdir(parents=True, exist_ok=True)
    compatible = (
        info["video_codec"] == "h264"
        and info["audio_codec"] in (None, "aac")
        and "mp4" in info["format"]
        and info["video_start_ms"] == 0
    )
    playback = source
    mapping = {"original_video_start_ms": info["video_start_ms"], "normalization_offset_ms": 0}
    if not compatible:
        playback = directory / "playback.mp4"
        filters = [
            "-map",
            "0:v:0",
            "-vf",
            "setpts=PTS-STARTPTS",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-threads",
            "2",
        ]
        if info["has_audio"]:
            delay = info["audio_start_ms"] - info["video_start_ms"]
            af = (
                f"asetpts=PTS-STARTPTS,adelay={delay}:all=1"
                if delay >= 0
                else f"atrim=start={-delay / 1000},asetpts=PTS-STARTPTS"
            )
            filters += ["-map", "0:a:0", "-af", af, "-c:a", "aac", "-b:a", "128k"]
        ffmpeg(config, ["-i", str(source)], [*filters, "-movflags", "+faststart", str(playback)])
    normalized_info = probe(playback, config)
    if abs(normalized_info["duration_ms"] - info["duration_ms"]) > 100:
        raise AppError("INVALID_MEDIA", "规范化后时间基准偏差超过 100ms，需人工检查媒体", 422)
    audio_path, audio_offset = None, 0
    if info["has_audio"]:
        audio_path = directory / "audio.wav"
        ffmpeg(
            config,
            ["-i", str(playback)],
            [
                "-map",
                "0:a:0",
                "-vn",
                "-af",
                "asetpts=PTS-STARTPTS",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(audio_path),
            ],
        )
        audio_offset = max(0, normalized_info["audio_start_ms"] - normalized_info["video_start_ms"])
    return {
        "playback": playback,
        "audio": audio_path,
        "audio_offset_ms": audio_offset,
        "mapping": mapping,
        "playback_info": normalized_info,
    }


def sha256(path):
    with Path(path).open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def cut(source, output, start_ms, end_ms, config):
    if not 0 <= start_ms < end_ms:
        raise AppError("INVALID_MEDIA", "无效选段范围", 422)
    ffmpeg(
        config,
        ["-i", str(source), "-ss", str(start_ms / 1000), "-t", str((end_ms - start_ms) / 1000)],
        [
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-threads",
            "2",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(output),
        ],
    )
