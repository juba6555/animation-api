#!/usr/bin/env python3
"""Fail if a token-like string is committed."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PATTERNS = [
    ("huggingface", re.compile(r"hf_[A-Za-z0-9]{30,}")),
    ("github", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("openai", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("aws", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("render", re.compile(r"rnd_[A-Za-z0-9]{20,}")),
]
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "data"}


def main() -> int:
    problems = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix in {".mp4", ".png", ".jpg", ".db"}:
            continue
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        for name, pattern in PATTERNS:
            for match in pattern.finditer(text):
                problems.append(f"{path.relative_to(ROOT)}: possible {name} secret ({match.group(0)[:4]}...)")
    if problems:
        print("\n".join(problems))
        return 1
    print("no secrets found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
