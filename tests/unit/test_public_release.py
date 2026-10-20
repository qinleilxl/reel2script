"""Publication policy regressions use fabricated data, never live credentials."""

import importlib.util
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "scripts/check_public_release.py"
spec = importlib.util.spec_from_file_location("public_release_check", SOURCE)
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


def test_public_policy_detects_tracked_private_files_and_redacts_values(tmp_path, monkeypatch):
    monkeypatch.setattr(policy, "ROOT", tmp_path)
    fabricated = "ghp_" + "a" * 36
    (tmp_path / "sample.txt").write_text(fabricated)
    (tmp_path / ".env").write_text("PRIVATE=value")
    count, findings = policy.inspect([Path("sample.txt"), Path(".env")])
    assert count == 2
    assert {item[2] for item in findings} == {"github-token", "private-file"}
    assert fabricated not in str(findings)


def test_public_policy_links_examples_and_symlinks(tmp_path, monkeypatch):
    monkeypatch.setattr(policy, "ROOT", tmp_path)
    (tmp_path / "README.md").write_text("[valid](guide.md) [missing](absent.md) [remote](https://example.com)")
    (tmp_path / "guide.md").write_text("# Guide")
    (tmp_path / ".env.example").write_text("API_KEY=CHANGE_ME")
    (tmp_path / "alias").symlink_to(tmp_path / "guide.md")
    _, findings = policy.inspect([Path("README.md"), Path(".env.example"), Path("alias")])
    assert {item[2] for item in findings} == {"broken-local-link", "symlink-review-required"}
