import hashlib
import json
import os
import threading
from collections import OrderedDict
from pathlib import Path

from .constants import Default, Env


def _env_nonneg_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if raw.isdigit():
        return int(raw)
    return default


class RenderCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, dict] = OrderedDict()
        self._hits = 0
        self._misses = 0

    @staticmethod
    def capacity() -> int:
        return _env_nonneg_int(Env.cache_size, Default.cache_size)

    @staticmethod
    def key(**parts) -> str:
        blob = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def get(self, cache_key: str) -> dict | None:
        if self.capacity() <= 0:
            return None
        with self._lock:
            item = self._entries.get(cache_key)
            if item is None:
                self._misses += 1
                return None
            self._entries.move_to_end(cache_key)
            self._hits += 1
            return item

    def put(self, cache_key: str, value: dict) -> None:
        cap = self.capacity()
        if cap <= 0:
            return
        with self._lock:
            self._entries[cache_key] = value
            self._entries.move_to_end(cache_key)
            while len(self._entries) > cap:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def stats(self) -> dict:
        with self._lock:
            return {
                "size": len(self._entries),
                "capacity": self.capacity(),
                "hits": self._hits,
                "misses": self._misses,
            }


class OutputCleaner:
    @staticmethod
    def prune(folder: Path) -> int:
        limit = _env_nonneg_int(Env.max_output_files, Default.max_output_files)
        if limit <= 0 or not folder.is_dir():
            return 0
        files = []
        try:
            for entry in folder.iterdir():
                if entry.is_file():
                    try:
                        files.append((entry.stat().st_mtime, entry))
                    except OSError:
                        continue
        except OSError:
            return 0
        if len(files) <= limit:
            return 0
        files.sort(key=lambda pair: pair[0])
        removed = 0
        for _, path in files[: len(files) - limit]:
            try:
                path.unlink()
                removed += 1
            except OSError:
                continue
        return removed


CACHE = RenderCache()
