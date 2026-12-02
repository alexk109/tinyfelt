"""Subprocess client for solver-cli with in-memory LRU + on-disk JSON cache."""
from __future__ import annotations

import hashlib
import json
import logging
import subprocess
import threading
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from collections import OrderedDict
from pathlib import Path
from typing import Any

from tinyfelt.osutil import no_window_kwargs
from tinyfelt.solver.locate import dev_build as _dev_build, find_binary

log = logging.getLogger(__name__)

DEFAULT_BINARY = _dev_build()
_KEY_FIELDS = ("board", "oop_range", "ip_range", "pot", "eff_stack", "sizes", "action_path",
               "max_iterations", "target_exploitability_pct", "dump_nodes", "dump_depth", "rake_rate", "rake_cap")


def request_key(request: dict[str, Any]) -> str:
    canon = {k: request.get(k) for k in _KEY_FIELDS}
    return hashlib.sha1(json.dumps(canon, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class SolverClient:
    def __init__(self, binary: str | Path | None = None, timeout_s: float = 20.0,
                 cache_dir: str | Path | None = ".solver_cache", lru_size: int = 256,
                 threads: int = 0, max_mb: float = 0) -> None:
        self.max_mb = max_mb  # on-disk cache limit (LRU by mtime); 0 = unlimited
        self._writes = 0
        self.threads = threads  # 0 = all cores, else RAYON_NUM_THREADS
        self.binary = str(binary or find_binary())
        self.timeout_s = timeout_s
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.lru_size = lru_size
        self._lru: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self.last_cached = False
        self.last_fail = ""  # "timeout" | "error:<kind>" for the last solve that returned None
        self._inflight: dict[str, Future] = {}
        self.stats = {"hits": 0, "misses": 0, "timeouts": 0, "errors": 0}

    def _remember(self, key: str, val: dict[str, Any]) -> None:
        with self._lock:
            self._lru[key] = val
            self._lru.move_to_end(key)
            while len(self._lru) > self.lru_size:
                self._lru.popitem(last=False)

    def peek(self, request: dict[str, Any]) -> dict[str, Any] | None:
        """Cached solver output for `request` (memory or disk), or None; never launches the solver."""
        return self._lookup(request_key(request))

    def _lookup(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            hit = self._lru.get(key)
            if hit is not None:
                self._lru.move_to_end(key)
        if hit is None and self.cache_dir:
            f = self.cache_dir / f"{key}.json"
            try:
                if f.exists():
                    hit = json.loads(f.read_text(encoding="utf-8"))
                    from .cache import touch
                    touch(f)
                    self._remember(key, hit)
            except (OSError, ValueError):
                hit = None
        return hit

    def prefetch(self, request: dict[str, Any], timeout: float | None = None) -> None:
        """Start solving `request` in a background thread (no-op if cached or already running);
        a later ``solve`` of the same request waits for it instead of starting a second solve."""
        key = request_key(request)
        with self._lock:
            if key in self._inflight:
                return
            if key in self._lru:
                return
            fut: Future = Future()
            self._inflight[key] = fut
        if self._lookup(key) is not None:
            with self._lock:
                self._inflight.pop(key, None)
            fut.set_result(None)
            return

        def work() -> None:
            try:
                fut.set_result(self._compute(key, request, timeout or self.timeout_s))
            except Exception as e:  # never leave waiters hanging
                fut.set_exception(e)
            finally:
                with self._lock:
                    self._inflight.pop(key, None)
        threading.Thread(target=work, daemon=True).start()

    def solve(self, request: dict[str, Any], timeout: float | None = None) -> dict[str, Any] | None:
        """Return the solver JSON output, or None on timeout/error. Sets ``last_cached``.
        `timeout` overrides the client default (also bounds the wait for a prefetch)."""
        key = request_key(request)
        self.last_cached = False
        self.last_fail = ""
        with self._lock:
            fut = self._inflight.get(key)
        if fut is not None:
            try:
                out = fut.result(timeout or self.timeout_s)
            except (FutureTimeout, Exception):
                return None
            if out is not None:
                return out
        hit = self._lookup(key)
        if hit is not None:
            self.stats["hits"] += 1
            self.last_cached = True
            return hit
        return self._compute(key, request, timeout or self.timeout_s)

    def _env(self) -> dict[str, str] | None:
        if self.threads <= 0:
            return None
        import os
        return {**os.environ, "RAYON_NUM_THREADS": str(self.threads)}

    def _compute(self, key: str, request: dict[str, Any], timeout_s: float) -> dict[str, Any] | None:
        self.stats["misses"] += 1
        try:
            proc = subprocess.run([self.binary], input=json.dumps(request, separators=(",", ":")),
                                  capture_output=True, text=True, encoding="utf-8", timeout=timeout_s, env=self._env(), **no_window_kwargs())
        except subprocess.TimeoutExpired:  # run() kills the child on timeout
            self.stats["timeouts"] += 1
            self.last_fail = "timeout"
            log.warning("solver timeout after %.1fs (board=%s)", timeout_s, request.get("board"))
            return None
        except OSError as e:
            self.stats["errors"] += 1
            self.last_fail = "error:launch"
            log.warning("solver launch failed: %s", e)
            return None
        try:
            out = json.loads(proc.stdout)
        except ValueError:
            out = None
        if proc.returncode != 0 or not isinstance(out, dict) or out.get("ok") is False:
            self.stats["errors"] += 1
            err = str((out or {}).get("error", "")) if isinstance(out, dict) else ""
            self.last_fail = "error:" + (err.split(":")[0].split(" ")[0] or "solver")[:30]
            log.warning("solver error: %s", (out or {}).get("error") if isinstance(out, dict) else proc.stderr[:200])
            return None
        self._remember(key, out)
        if self.cache_dir:
            try:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                (self.cache_dir / f"{key}.json").write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
                self._writes += 1
                if self.max_mb > 0 and self._writes % 20 == 1:
                    from .cache import evict_lru
                    evict_lru(self.cache_dir, self.max_mb)
            except OSError:
                pass
        return out
