"""Repository hygiene and secret-leak scanner for local pre-commit checks and CI."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Google API Key", re.compile(r"AIza[0-9A-Za-z\-_]{35}")),
    ("GitHub Classic PAT", re.compile(r"ghp_[0-9A-Za-z]{36}")),
    ("GitHub Fine-grained PAT", re.compile(r"github_pat_[0-9A-Za-z_]{20,}")),
    ("OpenAI-style Secret Key", re.compile(r"sk-[0-9A-Za-z]{20,}")),
    ("Private Key Header", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
]

FORBIDDEN_FILENAMES = {".env", ".env.local", ".env.production"}


def _tracked_and_unignored_files(root: Path) -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return [root / line for line in result.stdout.splitlines() if line.strip()]


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    findings: list[str] = []

    for path in _tracked_and_unignored_files(root):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if path.name in FORBIDDEN_FILENAMES:
            findings.append(f"Forbidden secret file tracked/unignored: {rel}")
            continue
        if rel.as_posix() == "scripts/security_check.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                findings.append(f"Potential {label} detected in {rel}")

    if findings:
        print("SECURITY CHECK FAILED:", file=sys.stderr)
        for item in findings:
            print(f"  - {item}", file=sys.stderr)
        sys.exit(1)

    print("Security hygiene check passed: 0 secrets or forbidden files detected.")


if __name__ == "__main__":
    main()
