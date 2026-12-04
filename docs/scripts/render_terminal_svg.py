#!/usr/bin/env python3
"""Render captured terminal output (with ANSI colours) as an SVG "screenshot".

    python3 docs/scripts/render_terminal_svg.py capture.txt docs/images/out.svg --title "abs-agent --help"

Used to produce the images in the README from real runs of the CLI.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown
from rich.terminal_theme import MONOKAI
from rich.text import Text


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("target", type=Path)
    p.add_argument("--title", default="abs-agent")
    p.add_argument("--width", type=int, default=110)
    p.add_argument("--markdown", action="store_true", help="Render the source as Markdown")
    a = p.parse_args()

    console = Console(
        record=True, width=a.width, force_terminal=True, color_system="truecolor", file=open("/dev/null", "w")
    )
    raw = a.source.read_text(errors="replace")
    console.print(Markdown(raw) if a.markdown else Text.from_ansi(raw))
    a.target.parent.mkdir(parents=True, exist_ok=True)
    console.save_svg(str(a.target), title=a.title, theme=MONOKAI)


if __name__ == "__main__":
    main()
