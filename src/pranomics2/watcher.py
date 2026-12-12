from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Awaitable

from watchdog.events import FileSystemEventHandler, FileCreatedEvent, FileMovedEvent
from watchdog.observers import Observer

from .state import StateDB
from .config import PipelineConfig


@dataclass
class WatcherConfig:
    watch_dir: Path
    stable_wait_sec: float = 3.0
    recursive: bool = True
    patterns: tuple[str, ...] = (".pod5", ".fastq.gz", ".fq.gz", ".bam")


class DebouncedHandler(FileSystemEventHandler):
    def __init__(
        self,
        config: WatcherConfig,
        on_file_ready: Callable[[Path], Awaitable[None]],
        loop: asyncio.AbstractEventLoop,
    ):
        super().__init__()
        self.config = config
        self.on_file_ready = on_file_ready
        self.loop = loop
        self.pending: dict[str, tuple[float, Path]] = {}
        self._task: asyncio.Task | None = None

    def on_created(self, event: FileCreatedEvent) -> None:
        if not event.is_directory:
            self._schedule_check(Path(event.src_path))

    def on_moved(self, event: FileMovedEvent) -> None:
        if not event.is_directory:
            self._schedule_check(Path(event.dest_path))

    def _schedule_check(self, path: Path) -> None:
        if not self._matches_pattern(path):
            return
        key = str(path)
        self.pending[key] = (time.time(), path)
        if self._task is None or self._task.done():
            self._task = asyncio.run_coroutine_threadsafe(self._check_pending(), self.loop)

    def _matches_pattern(self, path: Path) -> bool:
        name = path.name.lower()
        return any(name.endswith(pat) for pat in self.config.patterns)

    async def _check_pending(self) -> None:
        while self.pending:
            now = time.time()
            ready = []
            for key, (first_seen, path) in list(self.pending.items()):
                if now - first_seen >= self.config.stable_wait_sec:
                    if await self._is_stable(path):
                        ready.append((key, path))
            for key, path in ready:
                self.pending.pop(key, None)
                await self.on_file_ready(path)
            if self.pending:
                await asyncio.sleep(0.5)

    async def _is_stable(self, path: Path) -> bool:
        try:
            size1 = path.stat().st_size
            await asyncio.sleep(0.5)
            size2 = path.stat().st_size
            return size1 == size2 and size1 > 0
        except (OSError, FileNotFoundError):
            return False


class DirectoryWatcher:
    def __init__(self, config: PipelineConfig, state_db: StateDB):
        self.config = config
        self.state_db = state_db
        self.observer: Observer | None = None
        self.handler: DebouncedHandler | None = None
        self._paused = False
        self._loop = asyncio.get_event_loop()

    async def start(self) -> None:
        watch_dir = self.config.watch_dir
        watch_dir.mkdir(parents=True, exist_ok=True)

        # Initial scan for existing files
        await self._scan_existing_files()

        watcher_config = WatcherConfig(watch_dir=watch_dir)

        def on_file_ready(path: Path) -> Awaitable[None]:
            return self._process_file(path)

        self.handler = DebouncedHandler(watcher_config, on_file_ready, self._loop)
        self.observer = Observer()
        self.observer.schedule(self.handler, str(watch_dir), recursive=watcher_config.recursive)
        self.observer.start()

    async def stop(self) -> None:
        if self.observer:
            self.observer.stop()
            self.observer.join(timeout=5)
            self.observer = None

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    async def _scan_existing_files(self) -> None:
        """Scan watch directory for existing FASTQ/POD5/BAM files and add them as chunks."""
        watch_dir = self.config.watch_dir
        if not watch_dir.exists():
            return

        patterns = [".pod5", ".fastq.gz", ".fq.gz", ".bam"]
        for pattern in patterns:
            for file_path in watch_dir.rglob(f"*{pattern}"):
                if file_path.is_file():
                    try:
                        rel_path = file_path.relative_to(watch_dir)
                        parts = rel_path.parts
                        sample_id = parts[0] if parts else "unknown"
                        barcode = parts[1] if len(parts) > 1 else None
                        await self.state_db.add_chunk(file_path, sample_id)
                        sample = await self.state_db.get_sample(sample_id)
                        if not sample:
                            await self.state_db.add_sample(sample_id, condition="unknown", barcode=barcode, fastq_path=str(file_path))
                    except Exception:
                        pass  # Skip files that can't be processed

    @property
    def is_paused(self) -> bool:
        return self._paused

    async def _process_file(self, path: Path) -> None:
        if self._paused:
            return

        rel_path = path.relative_to(self.config.watch_dir)
        parts = rel_path.parts

        sample_id = parts[0] if parts else "unknown"
        barcode = parts[1] if len(parts) > 1 else None

        await self.state_db.add_chunk(path, sample_id)

        sample = await self.state_db.get_sample(sample_id)
        if not sample:
            await self.state_db.add_sample(sample_id, condition="unknown", barcode=barcode, fastq_path=str(path))


async def create_watcher(config: PipelineConfig, state_db: StateDB) -> DirectoryWatcher:
    watcher = DirectoryWatcher(config, state_db)
    await watcher.start()
    return watcher