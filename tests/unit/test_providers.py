import json
from pathlib import Path
import httpx
import pytest
from pydantic import ValidationError
from app.config import Settings
from app.errors import AppError
from app.providers.qwen import QwenOmni, QwenASR, normalize_asr
from app.schemas.script import Draft

FIXTURE = Path("tests/fixtures/omni.synthetic.json")


def test_no_key_no_fake_success():
    with pytest.raises(AppError, match="MODEL_AUTH_FAILED"):
        QwenOmni(Settings(_env_file=None))


def test_fixture_explicit_contract_only():
    assert Draft.model_validate_json(FIXTURE.read_text()).segments[0].timing_quality == "estimated"


def test_model_cannot_self_verify():
    raw = json.loads(FIXTURE.read_text())
    raw["segments"][0]["verification_status"] = "auto_verified"
    with pytest.raises(ValidationError):
        Draft.model_validate(raw)


def test_missing_scene_and_negative_time_rejected():
    for field, value in [("scene_id", "missing"), ("start_ms", -1), ("end_ms", 9999)]:
        raw = json.loads(FIXTURE.read_text())
        raw["segments"][0][field] = value
        with pytest.raises(ValidationError):
            Draft.model_validate(raw)


def test_provider_http_contract_and_unknown_usage():
    def respond(request):
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        assert body["messages"][0]["content"][0]["type"] == "video_url"
        return httpx.Response(
            200,
            json={
                "id": "synthetic-request",
                "choices": [{"finish_reason": "stop", "message": {"content": FIXTURE.read_text()}}],
            },
        )

    provider = QwenOmni(
        Settings(
            _env_file=None, dashscope_api_key="test-not-real", dashscope_base_url="https://test.invalid"
        ),
        httpx.Client(transport=httpx.MockTransport(respond)),
    )
    result = provider.generate("https://test.invalid/media.mp4")
    assert result.usage is None
    assert len(result.data.segments) == 1
    assert result.data.segments[0].delivery == "unknown"  # Missing new classification is not spoken.


@pytest.mark.parametrize("content", ["broken", "{}", '{"segments":[]}', "[]"])
def test_invalid_output_never_falls_back(content):
    provider = QwenOmni(
        Settings(_env_file=None, dashscope_api_key="test", dashscope_base_url="https://test.invalid"),
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
            )
        ),
    )
    with pytest.raises(AppError, match="MODEL_OUTPUT_INVALID"):
        provider.generate("https://test.invalid/media.mp4")


def test_asr_is_sentence_milliseconds_not_speaker_identity():
    result = normalize_asr(
        {"transcripts": [{"sentences": [{"text": "合成测试", "begin_time": 100, "end_time": 800}]}]},
        "test",
        250,
    )
    assert (result[0].start_ms, result[0].end_ms) == (350, 1050)
    assert result[0].metadata["speaker_cluster_id"] is None


@pytest.mark.parametrize("audio_family", [False, True])
def test_asr_model_families_use_distinct_real_http_contracts(monkeypatch, audio_family):
    from app.importers.network import SafeFetcher

    payloads = []
    model = "qwen-audio-3.1-asr-flash-filetrans" if audio_family else "qwen3-asr-flash-filetrans"

    def respond(request):
        if request.method == "POST":
            payloads.append(json.loads(request.content))
            return httpx.Response(200, json={"output": {"task_id": "synthetic-task"}})
        result = {"transcription_url": "https://test.invalid/result.json", "subtask_status": "SUCCEEDED"}
        return httpx.Response(
            200,
            json={
                "output": {"task_status": "SUCCEEDED", "results": [result]}
                if audio_family
                else {"task_status": "SUCCEEDED", "result": result}
            },
        )

    monkeypatch.setattr(
        SafeFetcher,
        "read",
        lambda *a, **k: json.dumps(
            {
                "transcripts": [
                    {"sentences": [{"text": "合成测试", "begin_time": 100, "end_time": 800, "speaker_id": 2}]}
                ]
            }
        ).encode(),
    )
    config = Settings(
        _env_file=None,
        dashscope_api_key="synthetic",
        dashscope_asr_base_url="https://test.invalid/api/v1",
        asr_model=model,
        asr_language="zh",
        asr_diarization_enabled=audio_family,
    )
    result = QwenASR(config, httpx.Client(transport=httpx.MockTransport(respond))).transcribe(
        "https://test.invalid/audio.wav"
    )
    body = payloads[0]
    assert body["input"] == (
        {"file_urls": ["https://test.invalid/audio.wav"]}
        if audio_family
        else {"file_url": "https://test.invalid/audio.wav"}
    )
    assert "context" not in body["input"] and "corpus" not in body["parameters"]
    assert body["parameters"]["language_hints" if audio_family else "language"] == (
        ["zh"] if audio_family else "zh"
    )
    assert result.data[0].metadata["speaker_cluster_id"] == 2
    assert result.data[0].model == model


def test_default_asr_cannot_claim_speaker_diarization():
    config = Settings(
        _env_file=None,
        dashscope_api_key="synthetic",
        dashscope_asr_base_url="https://test.invalid",
        asr_diarization_enabled=True,
    )
    with pytest.raises(AppError, match="ASR_CONFIG_INVALID"):
        QwenASR(config)
