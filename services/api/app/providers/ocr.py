"""Track-first subtitles, then sparse real OCR detection; never full OCR without a signal."""

import re
import shutil
import tempfile
import threading
from pathlib import Path
from PIL import Image, ImageOps
import pytesseract
from app.media.processing import ffmpeg
from app.schemas.script import Evidence

OVERLAY = re.compile(r"VIP|第.{1,6}集|年后|小时前|水印|版权|出品|抖音|快手|关注|剧场", re.I)


def classify(text):
    return "overlay" if OVERLAY.search(text) or not text.strip() else "dialogue_subtitle"


def parse_srt(text):
    def millis(t):
        h, m, s, ms = map(int, re.split(r"[:,.]", t))
        return ((h * 60 + m) * 60 + s) * 1000 + ms

    cues = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.splitlines()
        timing = next((i for i, line in enumerate(lines) if " --> " in line), None)
        if timing is None:
            continue
        start, end = lines[timing].split(" --> ")[:2]
        content = re.sub(r"<[^>]*>|\{[^}]*\}", "", "".join(lines[timing + 1 :])).strip()
        if content:
            cues.append(
                Evidence(
                    kind="subtitle",
                    model="embedded-subtitle",
                    start_ms=millis(start),
                    end_ms=millis(end.split()[0]),
                    text=content,
                    metadata={
                        "subtitle_kind": classify(content),
                        "reliable": True,
                        "source": "subtitle_track",
                    },
                )
            )
    return cues


def read_tesseract_frame(path, cropped=False):
    with Image.open(path) as frame:
        width, height = frame.size
        crop = (
            frame.copy()
            if cropped
            else frame.crop((int(width * 0.04), int(height * 0.62), int(width * 0.96), int(height * 0.94)))
        )
        mask = ImageOps.grayscale(crop).point(lambda value: 255 if value > 220 else 0)
        box = mask.getbbox()
        if box and box[3] - box[1] < height * 0.12:
            crop = crop.crop(
                (
                    max(0, box[0] - 10),
                    max(0, box[1] - 6),
                    min(crop.width, box[2] + 10),
                    min(crop.height, box[3] + 6),
                )
            )
        crop = crop.resize((crop.width * 4, crop.height * 4), Image.Resampling.LANCZOS)
        data = pytesseract.image_to_data(
            crop, lang="chi_sim+eng", config="--psm 13", output_type=pytesseract.Output.DICT, timeout=10
        )
    words = [(t, float(c)) for t, c in zip(data["text"], data["conf"]) if t.strip() and float(c) >= 0]
    return "".join(t for t, _ in words), sum(c for _, c in words) / len(words) if words else 0


_engines = threading.local()


def rapid_engine():
    if hasattr(_engines, "rapid"):
        return _engines.rapid
    import onnxruntime

    onnxruntime.disable_telemetry_events()
    from rapidocr_onnxruntime import RapidOCR

    _engines.rapid = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=2)
    return _engines.rapid


def read_frame(path, provider="rapidocr", cropped=False):
    if provider == "tesseract":
        return read_tesseract_frame(path, cropped)
    if provider != "rapidocr":
        raise ValueError("Unsupported configured OCR Provider")
    import numpy as np

    with Image.open(path) as frame:
        crop = frame.convert("RGB")
        if not cropped:
            crop = crop.crop((0, int(frame.height * 0.55), frame.width, int(frame.height * 0.95)))
        result, _ = rapid_engine()(np.array(crop))
    words = sorted(
        [row for row in result or [] if row[2] >= 0.45],
        key=lambda row: (min(point[1] for point in row[0]), min(point[0] for point in row[0])),
    )
    return "".join(row[1] for row in words), sum(row[2] * 100 for row in words) / len(words) if words else 0


def subtitle_evidence(storage, metadata, config, checkpoint, on_progress=None):
    warnings = []
    with tempfile.TemporaryDirectory(dir=config.work_dir) as directory:
        directory = Path(directory)
        source = directory / "source.mp4"
        storage.download(metadata["playback_key"], source)
        if metadata.get("subtitle_streams"):
            path = directory / "track.srt"
            try:
                ffmpeg(config, ["-i", str(source)], ["-map", "0:s:0", "-c:s", "srt", str(path)])
                cues = parse_srt(path.read_text())
                if on_progress:
                    on_progress(cues, metadata["duration_ms"])
                return {"data": [c.model_dump() for c in cues], "warnings": []}
            except Exception:
                warnings.append("subtitle_track_unavailable: 字幕轨不可转换，继续稀疏帧检测")
        if not config.enable_ocr_when_subtitles_detected:
            return {"data": [], "warnings": ["subtitle_detection_disabled: 字幕检测未启用"]}
        if config.ocr_provider == "tesseract" and (
            not shutil.which("tesseract") or not {"chi_sim", "eng"} <= set(pytesseract.get_languages())
        ):
            return {"data": [], "warnings": ["OCR_FAILED: 需要 Tesseract chi_sim/eng；未声明字幕已校验"]}
        duration = metadata["duration_ms"]
        # Decode once at the same estimated 500ms grid; crop before PNG encoding.
        frames = directory / "frames"
        frames.mkdir()
        checkpoint()
        ffmpeg(
            config,
            ["-i", str(source)],
            [
                "-vf",
                "fps=2:start_time=0,crop=iw:ih*0.4:0:ih*0.55",
                "-fps_mode",
                "vfr",
                "-frames:v",
                str((duration + 499) // 500),
                "-start_number",
                "0",
                str(frames / "%06d.png"),
            ],
            180,
        )
        sample_times = sorted(
            {
                min((duration - 1) // 500, int(duration * f) // 500) * 500
                for f in (0.08, 0.24, 0.4, 0.56, 0.72, 0.88)
            }
        )
        detections, sampled = [], {}
        for ms in sample_times:
            checkpoint()
            frame = frames / f"{ms // 500:06d}.png"
            if not frame.exists():
                continue
            text, confidence = read_frame(frame, config.ocr_provider, cropped=True)
            sampled[ms] = (text, confidence)
            if text and confidence >= 40 and classify(text) == "dialogue_subtitle":
                detections.append((text, confidence))
        if len({text for text, _ in detections}) < 2 and not any(conf >= 90 for _, conf in detections):
            return {
                "data": [],
                "warnings": [
                    *warnings,
                    "subtitle_detection_inconclusive: 未检出稳定字幕信号，不等于无字幕；低清素材需更强 OCR 或人工检查",
                ],
                "detection": "inconclusive",
            }
        cues = []
        # Triggered only after changing subtitle-like bottom text. Frame OCR is estimated, not forced alignment.
        previous = None
        for ms in range(0, duration, 500):
            checkpoint()
            if on_progress and ms % 5000 == 0:
                on_progress(cues, ms)
            frame = frames / f"{ms // 500:06d}.png"
            if not frame.exists():
                break
            text, confidence = (
                sampled[ms] if ms in sampled else read_frame(frame, config.ocr_provider, cropped=True)
            )
            frame.unlink(missing_ok=True)
            if not text:
                previous = None
                continue
            if previous and previous.text == text and previous.end_ms == ms:
                previous.end_ms = min(duration, ms + 500)
                continue
            previous = Evidence(
                kind="subtitle",
                model="rapidocr-ppocrv4-cpu" if config.ocr_provider == "rapidocr" else "tesseract-5",
                text=text,
                start_ms=ms,
                end_ms=min(duration, ms + 500),
                metadata={
                    "subtitle_kind": classify(text),
                    "confidence": confidence,
                    "reliable": False,
                    "timing_quality": "estimated",
                    "source": "burned_in_ocr",
                },
            )
            cues.append(previous)
        if on_progress:
            on_progress(cues, duration)
        # Until calibrated on the authorized truth set, confidence is not enough for unattended text replacement.
        warnings.append("burned_in_ocr_uncalibrated: OCR 为候选证据，尚未在授权真值集校准")
        return {
            "data": [c.model_dump() for c in cues],
            "warnings": warnings,
            "detection": "subtitle_signal_detected",
        }
