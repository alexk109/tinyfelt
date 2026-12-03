"""Subprocess client for solver-cli with in-memory LRU + on-disk JSON cache."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import select
import subprocess
import threading
import time
import weakref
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
    if request.get("dump_ev"):  # only when set, so keys of older cached solves stay valid
        canon["dump_ev"] = True
    return hashlib.sha1(json.dumps(canon, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def solve_key(request: dict[str, Any]) -> str:
    """Key of the *solve* (request without ``action_path``): requests sharing it reuse one solved game."""
    return request_key({**request, "action_path": None})


class _Server:
    """One ``solver-cli --serve`` child process (JSON lines). Spawned lazily, respawned after crash/kill."""

    def __init__(self, binary: str, env: dict[str, str] | None) -> None:
        self.binary, self.env = binary, env
        self.proc: subprocess.Popen | None = None
        self.busy = False
        self.last_skey = ""
        self.spawns = 0
        self._buf = b""

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def ensure(self) -> None:
        if self.alive():
            return
        self.kill()
        self.proc = subprocess.Popen([self.binary, "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=self.env)
        self.spawns += 1
        self._buf = b""
        self.last_skey = ""

    def kill(self) -> None:
        p, self.proc = self.proc, None
        self._buf = b""
        self.last_skey = ""
        if p is None:
            return
        try:
            p.kill()
        except OSError:
            pass
        for f in (p.stdin, p.stdout):
            try:
                if f:
                    f.close()
            except OSError:
                pass
        try:
            p.wait(timeout=2)
        except Exception:
            pass

    def request(self, line: bytes, timeout: float) -> bytes:
        """Send one request line, return one response line. TimeoutError on timeout (caller kills),
        EOFError/OSError when the process died."""
        self.ensure()
        p = self.proc
        assert p is not None and p.stdin is not None and p.stdout is not None
        deadline = time.monotonic() + timeout
        p.stdin.write(line + b"\n")
        p.stdin.flush()
        fd = p.stdout.fileno()
        parts = [self._buf]
        self._buf = b""
        while True:
            if b"\n" in parts[-1]:
                data = b"".join(parts)
                resp, _, self._buf = data.partition(b"\n")
                return resp
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            r, _, _ = select.select([fd], [], [], remaining)
            if not r:
                raise TimeoutError
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                raise EOFError("solver server exited")
            parts.append(chunk)


class _Job:
    """A background prefetch: its future, a tag for cancellation and the server it is running on."""

    def __init__(self, tag: Any) -> None:
        self.future: Future = Future()
        self.tag = tag
        self.cancelled = False
        self.server: _Server | None = None


_LIVE: "weakref.WeakSet[SolverClient]" = weakref.WeakSet()


def _close_all() -> None:
    for c in list(_LIVE):
        c.close()


import atexit  # noqa: E402

atexit.register(_close_all)


class SolverClient:
    def __init__(self, binary: str | Path | None = None, timeout_s: float = 20.0,
                 cache_dir: str | Path | None = "<default>", lru_size: int = 256,
                 threads: int = 0, max_mb: float = 0, serve: bool = True, pool: int = 2) -> None:
        """serve: keep ``solver-cli --serve`` processes alive (pool of up to `pool`; prefetches use at most
        pool-1 of them) instead of spawning one process per solve."""
        self.serve = serve
        self._cond = threading.Condition()
        self._servers: list[_Server] = []
        self._pool = max(1, pool)
        self._pf_slots = threading.Semaphore(max(1, self._pool - 1))
        self._jobs: dict[str, _Job] = {}
        self._inflight_skey: dict[str, Future] = {}
        _LIVE.add(self)
        self.max_mb = max_mb  # on-disk cache limit (LRU by mtime); 0 = unlimited
        self._writes = 0
        self.threads = threads  # 0 = all cores, else RAYON_NUM_THREADS
        self.binary = str(binary or find_binary())
        self.timeout_s = timeout_s
        from .cache import resolve_cache_dir
        self.cache_dir = resolve_cache_dir(cache_dir)
        self.lru_size = lru_size
        self._lru: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self.last_cached = False
        self.last_fail = ""  # "timeout" | "error:<kind>" for the last solve that returned None
        self._inflight: dict[str, Future] = {}
        self.stats = {"hits": 0, "misses": 0, "timeouts": 0, "errors": 0, "restarts": 0, "prefetched": 0,
                      "cancelled": 0}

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

    def prefetch(self, request: dict[str, Any], timeout: float | None = None, tag: Any = None) -> None:
        """Start solving `request` in a background thread (no-op if cached or already running);
        a later ``solve`` of the same request (or of the same game with another ``action_path``) waits for it
        instead of starting a second solve. `tag` groups prefetches for ``cancel_prefetch``."""
        key = request_key(request)
        skey = solve_key(request)
        with self._lock:
            if key in self._inflight or key in self._lru:
                return
            job = _Job(tag)
            self._inflight[key] = job.future
            self._jobs[key] = job
            self._inflight_skey.setdefault(skey, job.future)
        if self._lookup(key) is not None:
            self._finish_job(key, skey, job, None)
            return
        self.stats["prefetched"] += 1

        def work() -> None:
            res = None
            try:
                while not job.cancelled and not self._pf_slots.acquire(timeout=0.2):
                    pass
                if not job.cancelled:
                    try:
                        res = self._compute(key, request, timeout or self.timeout_s, job)
                    finally:
                        self._pf_slots.release()
            except Exception as e:  # never leave waiters hanging
                self._finish_job(key, skey, job, None, e)
                return
            self._finish_job(key, skey, job, res)
        threading.Thread(target=work, daemon=True).start()

    def _finish_job(self, key: str, skey: str, job: _Job, res: dict[str, Any] | None,
                    exc: Exception | None = None) -> None:
        with self._lock:
            self._inflight.pop(key, None)
            self._jobs.pop(key, None)
            if self._inflight_skey.get(skey) is job.future:
                del self._inflight_skey[skey]
        if exc is not None:
            job.future.set_exception(exc)
        else:
            job.future.set_result(res)

    def cancel_prefetch(self, tag: Any = None) -> int:
        """Cancel running/queued prefetches with this tag (all of them when tag is None). A running solve is
        stopped by killing its server process (respawned on demand), freeing the CPUs. Returns how many."""
        with self._lock:
            jobs = [j for j in self._jobs.values() if tag is None or j.tag == tag]
        for j in jobs:
            j.cancelled = True
            srv = j.server
            if srv is not None:
                srv.kill()
        self.stats["cancelled"] += len(jobs)
        return len(jobs)

    def solve(self, request: dict[str, Any], timeout: float | None = None) -> dict[str, Any] | None:
        """Return the solver JSON output, or None on timeout/error. Sets ``last_cached``.
        `timeout` overrides the client default (also bounds the wait for a prefetch)."""
        key = request_key(request)
        self.last_cached = False
        self.last_fail = ""
        with self._lock:
            fut = self._inflight.get(key)
            sfut = None if fut is not None else self._inflight_skey.get(solve_key(request))
        if fut is not None:
            try:
                out = fut.result(timeout or self.timeout_s)
            except (FutureTimeout, Exception):
                return None
            if out is not None:
                return out
        elif sfut is not None:  # same game, other path: let the prefetch finish, then re-walk it on that server
            try:
                sfut.result(timeout or self.timeout_s)
            except (FutureTimeout, Exception):
                pass
        hit = self._lookup(key)
        if hit is not None:
            self.stats["hits"] += 1
            self.last_cached = True
            return hit
        return self._compute(key, request, timeout or self.timeout_s)

    def _env(self) -> dict[str, str] | None:
        if self.threads <= 0:
            return None
        return {**os.environ, "RAYON_NUM_THREADS": str(self.threads)}

    # ---- server pool
    def _acquire(self, skey: str, deadline: float) -> _Server | None:
        with self._cond:
            while True:
                free = [x for x in self._servers if not x.busy]
                if not free and len(self._servers) < self._pool:
                    srv = _Server(self.binary, self._env())
                    self._servers.append(srv)
                    free = [srv]
                if free:
                    srv = next((x for x in free if x.last_skey == skey), None) or \
                        next((x for x in free if x.alive()), free[0])
                    srv.busy = True
                    return srv
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)

    def _release(self, srv: _Server) -> None:
        with self._cond:
            srv.busy = False
            self._cond.notify()

    def close(self) -> None:
        """Stop all server processes (they also exit by themselves when this process dies)."""
        with self._cond:
            servers, self._servers = self._servers, []
        for x in servers:
            x.kill()

    def _run_server(self, request: dict[str, Any], timeout_s: float, job: _Job | None
                    ) -> tuple[dict[str, Any] | None, str]:
        """(response, fail). Retries once on a crashed server; kills the server on timeout."""
        deadline = time.monotonic() + timeout_s
        srv = self._acquire(solve_key(request), deadline)
        if srv is None:
            return None, "timeout"
        try:
            if job is not None:
                job.server = srv
            line = json.dumps(request, separators=(",", ":")).encode()
            for attempt in (0, 1):
                if job is not None and job.cancelled:
                    return None, "cancelled"
                try:
                    raw = srv.request(line, max(0.05, deadline - time.monotonic()))
                    break
                except TimeoutError:
                    srv.kill()
                    return None, "timeout"
                except (EOFError, OSError, ValueError) as e:
                    srv.kill()
                    if job is not None and job.cancelled:
                        return None, "cancelled"
                    if isinstance(e, FileNotFoundError) or isinstance(e, PermissionError):
                        return None, "error:launch"
                    self.stats["restarts"] += 1
                    log.warning("solver server died (%s)%s", e, "; restarting" if attempt == 0 else "")
                    if attempt == 1 or time.monotonic() >= deadline:
                        return None, "error:crash"
            srv.last_skey = solve_key(request)
            try:
                out = json.loads(raw)
            except ValueError:
                srv.kill()
                return None, "error:badjson"
            return (out if isinstance(out, dict) else None), ""
        finally:
            if job is not None:
                job.server = None
            self._release(srv)

    def _run_oneshot(self, request: dict[str, Any], timeout_s: float) -> tuple[dict[str, Any] | None, str]:
        try:
            proc = subprocess.run([self.binary], input=json.dumps(request, separators=(",", ":")),
                                  capture_output=True, text=True, encoding="utf-8", timeout=timeout_s, env=self._env(), **no_window_kwargs())
        except subprocess.TimeoutExpired:  # run() kills the child on timeout
            return None, "timeout"
        except OSError as e:
            log.warning("solver launch failed: %s", e)
            return None, "error:launch"
        try:
            out = json.loads(proc.stdout)
        except ValueError:
            out = None
        if proc.returncode != 0 and not (isinstance(out, dict) and out.get("ok") is False):
            log.warning("solver error: %s", proc.stderr[:200])
        return (out if isinstance(out, dict) else None), ""

    def _compute(self, key: str, request: dict[str, Any], timeout_s: float, job: _Job | None = None
                 ) -> dict[str, Any] | None:
        self.stats["misses"] += 1
        out, fail = (self._run_server(request, timeout_s, job) if self.serve
                     else self._run_oneshot(request, timeout_s))
        if fail == "cancelled":
            self.last_fail = "cancelled"
            return None
        if fail == "timeout":
            self.stats["timeouts"] += 1
            self.last_fail = "timeout"
            log.warning("solver timeout after %.1fs (board=%s)", timeout_s, request.get("board"))
            return None
        if fail:
            self.stats["errors"] += 1
            self.last_fail = fail
            return None
        if not isinstance(out, dict) or out.get("ok") is False:
            self.stats["errors"] += 1
            err = str(out.get("error", "")) if isinstance(out, dict) else ""
            self.last_fail = "error:" + (err.split(":")[0].split(" ")[0] or "solver")[:30]
            log.warning("solver error: %s", err)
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
