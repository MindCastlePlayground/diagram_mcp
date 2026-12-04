import atexit
import json
import os
import queue
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from .constants import Msg, PathName


class NodeWorker:
    def __init__(self, root: Path, script: Path) -> None:
        self._root = root
        self._script = script
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._stdout_q: queue.Queue[str | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._next_id = 0
        atexit.register(self.close)

    def _start_locked(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        self._stop_locked()
        if shutil.which(PathName.node) is None:
            raise RuntimeError(Msg.node_missing)
        self._stdout_q = queue.Queue()
        self._stderr_lines = []
        proc = subprocess.Popen(
            [PathName.node, str(self._script), "--worker"],
            cwd=str(self._root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._proc = proc
        threading.Thread(target=self._read_stdout, args=(proc, self._stdout_q), daemon=True).start()
        threading.Thread(target=self._read_stderr, args=(proc, self._stderr_lines), daemon=True).start()

    @staticmethod
    def _read_stdout(proc: subprocess.Popen, out_q: queue.Queue) -> None:
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                out_q.put(line)
        finally:
            out_q.put(None)

    @staticmethod
    def _read_stderr(proc: subprocess.Popen, sink: list[str]) -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            sink.append(line.rstrip("\r\n"))
            if len(sink) > 40:
                del sink[:20]

    def _stop_locked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass

    def close(self) -> None:
        with self._lock:
            self._stop_locked()

    def request(self, payload: dict, timeout: int) -> dict:
        with self._lock:
            self._start_locked()
            assert self._proc is not None and self._proc.stdin is not None
            self._next_id += 1
            req_id = self._next_id
            wire = dict(payload)
            wire["id"] = req_id
            try:
                self._proc.stdin.write(json.dumps(wire, ensure_ascii=False) + "\n")
                self._proc.stdin.flush()
            except OSError as exc:
                self._stop_locked()
                raise RuntimeError(f"node worker write failed: {exc}") from exc

            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._stop_locked()
                    raise subprocess.TimeoutExpired(cmd="node render.js --worker", timeout=timeout)
                try:
                    line = self._stdout_q.get(timeout=remaining)
                except queue.Empty:
                    self._stop_locked()
                    raise subprocess.TimeoutExpired(cmd="node render.js --worker", timeout=timeout)
                if line is None:
                    err = "\n".join(self._stderr_lines)[-2000:]
                    rc = self._proc.poll() if self._proc else None
                    self._stop_locked()
                    raise RuntimeError(err or f"{Msg.empty_renderer} (exit {rc})")
                text = line.strip()
                if not text:
                    continue
                try:
                    data = json.loads(text)
                except json.JSONDecodeError as exc:
                    err = "\n".join(self._stderr_lines)[-1000:]
                    self._stop_locked()
                    raise RuntimeError(f"{Msg.empty_renderer}: {exc}; {err}") from exc
                if not isinstance(data, dict):
                    self._stop_locked()
                    raise RuntimeError(Msg.empty_renderer)
                if data.get("id") != req_id:
                    continue
                data.pop("id", None)
                return data


class PlantumlPipeWorker:
    def __init__(self, jar: Path, fmt: str, limit_size: str, security_profile: str) -> None:
        self._jar = jar
        self._fmt = fmt
        self._limit_size = limit_size
        self._security_profile = security_profile
        self._delimiter = f"__DIAGRAM_MCP_END_{uuid.uuid4().hex}__"
        self._marker = self._delimiter.encode("ascii")
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._stdout_q: queue.Queue[bytes | None] = queue.Queue()
        self._stderr_q: queue.Queue[str | None] = queue.Queue()
        self._buf = bytearray()
        atexit.register(self.close)

    def _start_locked(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        self._stop_locked()
        cmd = [
            PathName.java,
            "-Djava.awt.headless=true",
            f"-DPLANTUML_LIMIT_SIZE={self._limit_size}",
        ]
        if self._security_profile:
            cmd.append(f"-DPLANTUML_SECURITY_PROFILE={self._security_profile}")
        cmd.extend([
            "-jar",
            str(self._jar),
            "-charset",
            "UTF-8",
            "-pipe",
            "-pipedelimitor",
            self._delimiter,
            f"-t{self._fmt}",
        ])
        self._stdout_q = queue.Queue()
        self._stderr_q = queue.Queue()
        self._buf = bytearray()
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._proc = proc
        threading.Thread(target=self._read_bytes, args=(proc.stdout, self._stdout_q), daemon=True).start()
        threading.Thread(target=self._read_err, args=(proc.stderr, self._stderr_q), daemon=True).start()

    @staticmethod
    def _read_bytes(stream, out_q: queue.Queue) -> None:
        try:
            fd = stream.fileno()
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                out_q.put(chunk)
        except OSError:
            pass
        finally:
            out_q.put(None)

    @staticmethod
    def _read_err(stream, err_q: queue.Queue) -> None:
        try:
            for raw in stream:
                err_q.put(raw.decode("utf-8", "replace"))
        except OSError:
            pass
        finally:
            err_q.put(None)

    def _drain_stderr(self, wait: float = 0.02) -> str:
        lines: list[str] = []
        deadline = time.monotonic() + wait
        while True:
            remaining = deadline - time.monotonic()
            try:
                item = self._stderr_q.get(timeout=max(0.0, remaining))
            except queue.Empty:
                break
            if item is None:
                break
            lines.append(item)
            deadline = time.monotonic() + 0.01
        return "".join(lines)

    def _stop_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._buf = bytearray()
        if proc is None:
            return
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass

    def close(self) -> None:
        with self._lock:
            self._stop_locked()

    def render(self, source: str, timeout: int) -> tuple[bytes, str]:
        with self._lock:
            self._start_locked()
            assert self._proc is not None and self._proc.stdin is not None
            # Drain any stale stderr before sending.
            self._drain_stderr(wait=0.0)
            payload = source if source.endswith("\n") else source + "\n"
            try:
                self._proc.stdin.write(payload.encode("utf-8"))
                self._proc.stdin.flush()
            except OSError as exc:
                self._stop_locked()
                raise RuntimeError(f"plantuml pipe write failed: {exc}") from exc

            deadline = time.monotonic() + timeout
            while True:
                idx = self._buf.find(self._marker)
                if idx != -1:
                    data = bytes(self._buf[:idx])
                    after = idx + len(self._marker)
                    while after < len(self._buf) and self._buf[after] in (10, 13):
                        after += 1
                    del self._buf[:after]
                    err = self._drain_stderr(wait=0.03)
                    return data, err
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._stop_locked()
                    raise subprocess.TimeoutExpired(cmd="java -jar plantuml.jar -pipe", timeout=timeout)
                try:
                    chunk = self._stdout_q.get(timeout=remaining)
                except queue.Empty:
                    self._stop_locked()
                    raise subprocess.TimeoutExpired(cmd="java -jar plantuml.jar -pipe", timeout=timeout)
                if chunk is None:
                    err = self._drain_stderr(wait=0.05)
                    self._stop_locked()
                    raise RuntimeError(err or "plantuml pipe exited unexpectedly")
                self._buf.extend(chunk)


class WorkerPool:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._node: NodeWorker | None = None
        self._plantuml: dict[tuple[str, str, str], PlantumlPipeWorker] = {}

    def node(self, root: Path, script: Path) -> NodeWorker:
        with self._lock:
            if self._node is None:
                self._node = NodeWorker(root, script)
            return self._node

    def plantuml(self, jar: Path, fmt: str, limit_size: str, security_profile: str) -> PlantumlPipeWorker:
        key = (fmt, limit_size, security_profile)
        with self._lock:
            worker = self._plantuml.get(key)
            if worker is None:
                worker = PlantumlPipeWorker(jar, fmt, limit_size, security_profile)
                self._plantuml[key] = worker
            return worker

    def close_all(self) -> None:
        with self._lock:
            if self._node is not None:
                self._node.close()
                self._node = None
            for worker in self._plantuml.values():
                worker.close()
            self._plantuml.clear()


WORKERS = WorkerPool()
