"""Offline publication checks. Prints file/line/rule only, never matched secrets.

Complements Gitleaks; this bounded policy scan is not a complete security audit.
"""

import argparse
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
RULES = {
    "private-key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "github-token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"),
    "provider-key": re.compile(r"\bsk-[A-Za-z0-9]{24,}"),
    "aws-access-key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "signed-url": re.compile(r"(?:X-Amz-Signature|X-Amz-Credential)=[A-Za-z0-9%/]{20,}", re.I),
    "personal-home": re.compile(r"/(?:Users|home)/[A-Za-z0-9_.-]+/"),
}
PRIVATE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".age", ".dump", ".bundle", ".db", ".sqlite", ".mp4", ".mov", ".mkv", ".webm", ".wav", ".mp3"}


def candidate_paths():
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, capture_output=True, check=True,
    )
    return sorted({Path(name) for name in result.stdout.decode().split("\0") if name})


def inspect(paths):
    findings = []
    count = 0
    for relative in paths:
        path = ROOT / relative
        if path.is_symlink():
            findings.append((str(relative), 1, "symlink-review-required"))
            continue
        if not path.is_file():
            continue
        count += 1
        private = (
            "var" in relative.parts
            or path.suffix.lower() in PRIVATE_SUFFIXES
            or (path.name.startswith(".env") and not path.name.endswith(".example"))
        )
        if private:
            findings.append((str(relative), 1, "private-file"))
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        source = data.decode("utf-8", errors="replace")
        for line_number, line in enumerate(source.splitlines(), 1):
            for rule, pattern in RULES.items():
                if pattern.search(line):
                    findings.append((str(relative), line_number, rule))
        if path.suffix == ".md":
            # Only Markdown link targets; inline code examples are not links.
            for match in re.finditer(r"\[[^\]\n]+\]\(([^)\n]+)\)", source):
                target = match.group(1).split(' "', 1)[0].strip("<>")
                parsed = urlsplit(target)
                if parsed.scheme or target.startswith("#"):
                    continue
                resolved = path.parent / unquote(parsed.path)
                if not resolved.exists():
                    line_number = source.count("\n", 0, match.start()) + 1
                    findings.append((str(relative), line_number, "broken-local-link"))
    return count, findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    count, findings = inspect(candidate_paths())
    for file, line, rule in findings:
        print(f"{file}:{line}: {rule}")
    print(f"Public content checks: {count} files, {len(findings)} findings. Run Gitleaks separately.")
    return bool(findings)


if __name__ == "__main__":
    raise SystemExit(main())
