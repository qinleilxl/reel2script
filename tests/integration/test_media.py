from pathlib import Path
import shutil
import pytest
from app.config import Settings
from app.errors import AppError
from app.media.processing import probe, prepare, run_command

pytestmark = pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="requires real FFmpeg"
)


@pytest.fixture
def synthetic_video(tmp_path):
    """Real generated media; no AI recognition results. Never loaded by production."""
    path = tmp_path / "synthetic.mp4"
    run_command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=320x180:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            "-y",
            str(path),
        ]
    )
    return path


def test_actual_probe_audio_extraction(synthetic_video, tmp_path):
    config = Settings(_env_file=None)
    info = probe(synthetic_video, config)
    assert info["has_audio"] and info["duration_ms"] == 2000
    artifacts = prepare(synthetic_video, tmp_path / "derived", info, config)
    assert Path(artifacts["audio"]).stat().st_size > 16000
    assert artifacts["audio_offset_ms"] == 0


def test_no_audio_not_invented(tmp_path):
    source = tmp_path / "silent.mp4"
    run_command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=160x90:d=1",
            "-c:v",
            "libx264",
            "-y",
            str(source),
        ]
    )
    config = Settings(_env_file=None)
    info = probe(source, config)
    assert not info["has_audio"]
    assert prepare(source, tmp_path / "output", info, config)["audio"] is None


def test_corrupt_and_empty_media_rejected(tmp_path):
    for content in [b"", b"this is not a video"]:
        path = tmp_path / "corrupt.mp4"
        path.write_bytes(content)
        with pytest.raises(AppError, match="INVALID_MEDIA"):
            probe(path, Settings(_env_file=None))


def test_late_audio_keeps_playback_clock_after_normalization(tmp_path):
    import wave
    import array

    source = tmp_path / "late-audio.mkv"
    run_command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=160x90:d=2",
            "-itsoffset",
            "0.75",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=700:duration=1",
            "-c:v",
            "libx264",
            "-c:a",
            "pcm_s16le",
            "-y",
            str(source),
        ]
    )
    config = Settings(_env_file=None)
    info = probe(source, config)
    assert 700 <= info["audio_start_ms"] <= 800
    prepared = prepare(source, tmp_path / "normalized", info, config)
    with wave.open(str(prepared["audio"]), "rb") as wav:
        rate = wav.getframerate()
        samples = array.array("h", wav.readframes(wav.getnframes()))
    first = next(index for index, value in enumerate(samples) if abs(value) > 100)
    global_audio_start = prepared["audio_offset_ms"] + first / rate * 1000
    assert abs(global_audio_start - 750) < 60
