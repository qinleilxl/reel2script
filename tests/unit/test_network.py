import socket
import pytest
from app.errors import AppError
from app.importers.network import validate_url
from app.importers.resolvers import seal, unseal, masked_url
from app.config import Settings


def dns(ip):
    return lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]


@pytest.mark.parametrize(
    "url,ip",
    [
        ("http://example.com/a", "8.8.8.8"),
        ("https://user:pass@example.com", "8.8.8.8"),
        ("https://example.com:444/a", "8.8.8.8"),
        ("https://localhost/a", "127.0.0.1"),
        ("https://example.com/a", "127.0.0.1"),
        ("https://example.com/a", "10.0.0.1"),
        ("https://example.com/a", "169.254.169.254"),
        ("https://example.com/a", "::1"),
        ("https://example.com/a", "::ffff:127.0.0.1"),
        ("https://example.com/a", "fc00::1"),
        ("https://example.com.evil.com/a", "8.8.8.8"),
    ],
)
def test_reject_before_connect(url, ip):
    with pytest.raises(AppError):
        validate_url(url, ["example.com"], resolver=dns(ip))


def test_pin_public_ip_and_check_all_dns_answers():
    assert validate_url("https://example.com/a", ["example.com"], resolver=dns("8.8.8.8"))[2] == "8.8.8.8"
    with pytest.raises(AppError):
        validate_url(
            "https://example.com/a",
            ["example.com"],
            resolver=lambda *a, **k: dns("8.8.8.8")() + dns("10.0.0.1")(),
        )


def test_source_reference_is_encrypted_and_owner_bound():
    config = Settings(_env_file=None, session_secret="test-only-secret-at-least-32-characters")
    url = "https://example.com/video.mp4?token=not-real"
    ref = seal(url, "a", config)
    assert "token" not in ref and unseal(ref, "a", config) == url
    with pytest.raises(AppError):
        unseal(ref, "b", config)
    assert "not-real" not in masked_url(url)
