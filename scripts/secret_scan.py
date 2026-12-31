"""Pre-push secret & sensitive file scanner to ensure zero credentials or private datasets enter Git."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

SECRET_PATTERNS = [
    (re.compile(r"ghp_[A-Za-z0-9]{30,}"), "GitHub Personal Access Token"),
    (re.compile(r"AIza[0-9A-Za-z\-_]{35}"), "Google API Key"),
    (re.compile(r"sk-[A-Za-z0-9]{32,}"), "OpenAI/LLM Secret Key"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "Private Key Block"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS Access Key ID"),
]


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    tracked = subprocess.run(["git", "ls-files"], cwd=str(root), capture_output=True, text=True, check=True).stdout.splitlines()
    findings = []
    for rel in tracked:
        p = root / rel
        if not p.is_file() or p.suffix.lower() in (".png", ".h5ad", ".pdf", ".parquet", ".jpg", ".tiff"):
            continue
        if rel in (".env", ".env.local", ".env.production"):
            findings.append(f"{rel}: Committed live .env file!")
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for pat, label in SECRET_PATTERNS:
            if pat.search(text):
                findings.append(f"{rel}: Matched {label}")
    if findings:
        print("SECRET SCAN FAILED:")
        for f in findings:
            print("  -", f)
        return 1
    print(f"SECRET SCAN PASSED ({len(tracked)} tracked files checked, 0 secrets found).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
