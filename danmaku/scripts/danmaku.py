#!/usr/bin/env python3
"""Entry point used by the skill: python scripts/danmaku.py <command> ...

Works without installing the package; dependencies are Pillow and
imageio-ffmpeg (pip install -r requirements.txt)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from danmakugen.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
