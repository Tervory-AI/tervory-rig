#!/usr/bin/env python3
"""One Tank: this repo holds no copy of Tank, and images take Tank files only from the tank build context."""
import pathlib
import re
import subprocess
import sys

root = pathlib.Path(__file__).resolve().parents[1]
files = subprocess.check_output(["git", "ls-files"], cwd=root, text=True).splitlines()
needle = "vendor/" + "tervory-tank"
problems = []
for name in files:
    path = root / name
    if name.startswith(needle + "/"):
        problems.append(f"{name}: a file from the Tank copy is still tracked")
        continue
    if name.endswith(".md") or not path.is_file():
        continue
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        continue
    if needle in text:
        problems.append(f"{name}: mentions {needle}")
    if re.search(r"(^|/)Dockerfile[^/]*$", name):
        joined = re.sub(r"\\\n", " ", text)
        for line in joined.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].upper() == "COPY" and "--from=tank" in parts[1:]:
                if len(parts) != 4 or parts[1] != "--from=tank" or re.search(r"[*?\[\]]|\.\.|^/", parts[2]):
                    problems.append(f"{name}: write Tank copies as COPY --from=tank <one path> <dest>: {line.strip()}")
if not (root / "scripts" / "tank.sh").is_file():
    problems.append("scripts/tank.sh is missing")
for problem in problems:
    print(problem, file=sys.stderr)
sys.exit(1 if problems else 0)
