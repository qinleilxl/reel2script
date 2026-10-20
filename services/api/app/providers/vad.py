import wave
import webrtcvad
from app.schemas.script import Evidence


def detect_speech(path, offset_ms=0, mode=3):
    """CPU WebRTC VAD. Candidate evidence only; never invents speech text."""
    detector = webrtcvad.Vad(mode)
    result, start, voiced, last_voiced = [], None, 0, 0
    with wave.open(str(path), "rb") as audio:
        if audio.getnchannels() != 1 or audio.getsampwidth() != 2 or audio.getframerate() != 16000:
            raise ValueError("VAD requires 16kHz mono PCM16")
        frame_ms, frame_bytes, time_ms = 30, 960, 0
        while frame := audio.readframes(frame_bytes // 2):
            if len(frame) < frame_bytes:
                break
            speech = detector.is_speech(frame, 16000)
            if speech:
                if start is None:
                    start = time_ms
                voiced += frame_ms
                last_voiced = time_ms + frame_ms
            if start is not None and time_ms - last_voiced >= 240:
                if voiced >= 240:
                    result.append(
                        Evidence(
                            kind="vad",
                            model="webrtcvad-3",
                            start_ms=start + offset_ms,
                            end_ms=last_voiced + offset_ms,
                            metadata={"candidate_only": True, "voiced_ms": voiced},
                        )
                    )
                start, voiced = None, 0
            time_ms += frame_ms
        if start is not None and voiced >= 240:
            result.append(
                Evidence(
                    kind="vad",
                    model="webrtcvad-3",
                    start_ms=start + offset_ms,
                    end_ms=last_voiced + offset_ms,
                    metadata={"candidate_only": True, "voiced_ms": voiced},
                )
            )
    return result
