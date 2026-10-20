"""Export dependency license metadata (not a binary distribution compliance audit)."""

import importlib.metadata
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    python = []
    for line in (ROOT / "services/api/requirements.lock").read_text().splitlines():
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([^\s]+)", line.strip())
        if not match:
            continue
        name, version = match.groups()
        try:
            metadata = importlib.metadata.metadata(name)
            license = metadata.get("License-Expression") or metadata.get("License") or "UNKNOWN"
            if license == "UNKNOWN":
                distribution = importlib.metadata.distribution(name)
                for file in distribution.files or []:
                    if str(file).endswith("/licenses/LICENSE"):
                        text = distribution.locate_file(file).read_text()
                        if "The MIT License" in text:
                            license = "MIT"
                        elif "Neither the name of" in text and "Redistribution and use" in text:
                            license = "BSD-3-Clause"
                        break
            if len(license) > 160 or "\n" in license:
                license = "; ".join(
                    item.split(" :: ")[-1]
                    for item in metadata.get_all("Classifier", [])
                    if item.startswith("License ::")
                ) or "See distribution license files"
        except importlib.metadata.PackageNotFoundError:
            license = "UNKNOWN (distribution not installed)"
        python.append({"name": name, "version": version, "license": license})
    lock = json.loads((ROOT / "apps/web/package-lock.json").read_text())
    npm = []
    for location, package in lock["packages"].items():
        if not location:
            continue
        npm.append({
            "name": package.get("name") or location.rsplit("node_modules/", 1)[-1],
            "version": package.get("version", "UNKNOWN"),
            "license": package.get("license", "UNKNOWN"),
            "development": bool(package.get("dev")),
        })
    result = {
        "scope": "Locked Python/npm metadata only; excludes container system packages and model weights.",
        "notice": "Third-party licenses apply independently. Inspect full license/NOTICE files before binary distribution.",
        "python": sorted(python, key=lambda item: item["name"].lower()),
        "npm": sorted(npm, key=lambda item: (item["name"], item["version"])),
    }
    target = ROOT / "docs/third-party-licenses.json"
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(f"Exported {len(python)} Python and {len(npm)} npm license metadata entries.")


if __name__ == "__main__":
    main()
