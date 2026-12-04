"""Check that no tracked file holds content that must not be public.

    python scripts/check_public.py           # all tracked files
    python scripts/check_public.py FILE...   # only these files

The repo is public. This catches the mistakes that are easy to make: credentials, IP
addresses, and names from the closed source code of dProB or Simbox (C# files and
namespaces, ADR numbers). It cannot catch everything; AGENTS.md has the rules.

A line that is fine on purpose can end with the marker "public-check: ok". Exit code 1
when something was found.
"""

import re
import subprocess
import sys

RULES = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("AWS key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("API key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("secret value", re.compile(
        r"""(?i)(secret|password|passwd|api_?key|token)\w*\s*[:=]\s*["'](?!https?://)[^"'\s]{8,}["']""")),
    ("secret in .env", re.compile(r"(?i)^\s*\w*(SECRET|PASSWORD|TOKEN)\s*=\s*\S+")),
    # Four dot-separated numbers that are not part of a longer version string
    ("IP address", re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")),
    ("C# source file", re.compile(r"\b[A-Z]\w+\.cs\b")),
    ("C# namespace", re.compile(r"\bBII\.(Common|Core|DProB|Simbox)\b")),
    ("ADR reference", re.compile(r"\bADR[ -]?\d{2,}")),
    ("closed repo reference", re.compile(r"(?i)\b(simbox|dprob) repo\b")),
]

ALLOWED_IPS = {"127.0.0.1", "0.0.0.0"}
SKIP_SUFFIXES = (".lock", ".blend", ".png", ".jpg", ".webp", ".gif", ".laz", ".las", ".whl",
                 ".zip", ".pdf", ".tif", ".tiff", ".fbx", ".glb", ".step", ".stp")
SKIP_FILES = {"scripts/check_public.py"}
MARKER = "public-check: ok"


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout
    return [f for f in out.decode("utf-8").split("\0") if f]


def check_file(path):
    found = []
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.readlines()
    except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
        return found
    for number, line in enumerate(lines, 1):
        if MARKER in line:
            continue
        for name, pattern in RULES:
            for match in pattern.finditer(line):
                if name == "IP address" and match.group(0) in ALLOWED_IPS:
                    continue
                if name == "secret in .env" and not path.endswith((".env", ".env.example")):
                    continue
                found.append(f"{path}:{number}: {name}: {match.group(0)}")
    return found


def main():
    files = [f.replace("\\", "/") for f in sys.argv[1:]] or tracked_files()
    found = []
    for path in files:
        if path in SKIP_FILES or path.lower().endswith(SKIP_SUFFIXES):
            continue
        found += check_file(path)
    for line in found:
        print(line)
    if found:
        print(f"\n{len(found)} finding(s). Remove them, or end the line with "
              f'"{MARKER}" if it is fine to publish.')
        sys.exit(1)
    print(f"check_public: {len(files)} files, nothing found")


if __name__ == "__main__":
    main()
