"""Render the archived pixel art (JSON cells: [char, fg, bg]) to .ans files you can `cat` in a terminal.

    uv run python design/archive/old-art/preview.py      # writes <name>.ans next to each .json
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent


def _hex(c: object) -> tuple[int, int, int] | None:
    if not (isinstance(c, str) and c.startswith("#")):
        return None
    c = c[1:]
    if len(c) == 3:
        c = "".join(x * 2 for x in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def to_ans(data: dict) -> str:
    out = []
    for row in data["cells"]:
        line = ""
        for ch, fg, bg in row:
            f, b = _hex(fg), _hex(bg)
            sgr = []
            if f:
                sgr.append("38;2;%d;%d;%d" % f)
            if b:
                sgr.append("48;2;%d;%d;%d" % b)
            line += (f"\x1b[{';'.join(sgr)}m" if sgr else "\x1b[0m") + (ch or " ")
        out.append(line + "\x1b[0m")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    for p in sorted(HERE.glob("*.json")):
        p.with_suffix(".ans").write_text(to_ans(json.loads(p.read_text())))
        print("wrote", p.with_suffix(".ans").name)
