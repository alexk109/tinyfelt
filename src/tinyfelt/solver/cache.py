"""On-disk cache housekeeping: LRU eviction by mtime (reads touch the file, see ``touch``)."""
from __future__ import annotations

import os
from pathlib import Path


def touch(f: Path) -> None:
    try:
        os.utime(f)
    except OSError:
        pass


def cache_size_mb(root: Path) -> float:
    return sum(f.stat().st_size for f in root.rglob("*.json") if f.is_file()) / 2**20


def evict_lru(root: str | Path | None, max_mb: float, include_library: bool = False) -> int:
    """Delete least-recently-used ``*.json`` files under `root` (recursive, oldest mtime first) until the total
    is <= max_mb. max_mb <= 0 = unlimited. Returns the number of files removed.
    The presolved flop library (``presolved/``) is built on purpose: it is skipped (and not counted) unless
    include_library=True (only an explicit ``tinyfelt presolve --max-mb``)."""
    if not root or max_mb <= 0:
        return 0
    root = Path(root)
    if not root.exists():
        return 0
    files = []
    keep_library = not include_library
    for f in root.rglob("*.json"):
        if keep_library and "presolved" in f.relative_to(root).parts:
            continue
        try:
            st = f.stat()
        except OSError:
            continue
        files.append((st.st_mtime, st.st_size, f))
    total = sum(s for _, s, _ in files)
    limit = int(max_mb * 2**20)
    removed = 0
    for _, size, f in sorted(files, key=lambda t: t[0]):
        if total <= limit:
            break
        try:
            f.unlink()
        except OSError:
            continue
        total -= size
        removed += 1
    return removed


DEFAULT_CACHE = "<default>"  # sentinel: resolve with default_cache_dir()


def default_cache_dir() -> Path:
    """Solver cache + presolved flop library: $TINYFELT_SOLVER_CACHE, else <tinyfelt home>/solver_cache
    (independent of the current directory, so an installed `tinyfelt` finds its library anywhere)."""
    env = os.environ.get("TINYFELT_SOLVER_CACHE")
    if env:
        return Path(env).expanduser()
    from tinyfelt.config import home_dir
    return home_dir() / "solver_cache"


def resolve_cache_dir(cache_dir: "str | Path | None") -> "Path | None":
    if cache_dir is None or cache_dir == "":
        return None
    return default_cache_dir() if cache_dir == DEFAULT_CACHE else Path(cache_dir)
