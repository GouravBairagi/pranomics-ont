from __future__ import annotations

import aiosqlite
import hashlib
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT NOT NULL UNIQUE,
    sample_id TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    mapped_reads INTEGER DEFAULT 0,
    error_msg TEXT DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS checkpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id TEXT NOT NULL,
    total_mapped_reads INTEGER NOT NULL,
    checkpoint_num INTEGER NOT NULL,
    deg_results_path TEXT,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS samples (
    sample_id TEXT PRIMARY KEY,
    condition TEXT NOT NULL,
    barcode TEXT,
    fastq_path TEXT,
    bam_path TEXT,
    total_chunks INTEGER DEFAULT 0,
    completed_chunks INTEGER DEFAULT 0,
    total_mapped_reads INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_chunks_sample_status ON chunks(sample_id, status);
CREATE INDEX IF NOT EXISTS idx_checkpoints_sample ON checkpoints(sample_id);
"""


@dataclass(slots=True)
class ChunkRecord:
    id: int | None
    file_path: str
    sample_id: str
    sha256: str
    status: str
    mapped_reads: int
    error_msg: str
    created_at: float
    updated_at: float


@dataclass(slots=True)
class SampleRecord:
    sample_id: str
    condition: str
    barcode: str | None
    fastq_path: str | None
    bam_path: str | None
    total_chunks: int
    completed_chunks: int
    total_mapped_reads: int


class StateDB:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if not self._conn:
            raise RuntimeError("Database not connected")
        return self._conn

    async def add_chunk(self, file_path: Path, sample_id: str) -> int:
        sha256 = await self._compute_sha256(file_path)
        now = time.time()
        cursor = await self.conn.execute(
            "INSERT OR IGNORE INTO chunks (file_path, sample_id, sha256, status, created_at, updated_at) VALUES (?, ?, ?, 'PENDING', ?, ?)",
            (str(file_path), sample_id, sha256, now, now),
        )
        await self.conn.commit()
        return cursor.lastrowid or 0

    async def _compute_sha256(self, file_path: Path) -> str:
        h = hashlib.sha256()
        with file_path.open("rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()

    async def update_chunk_status(self, chunk_id: int, status: str, mapped_reads: int = 0, error_msg: str = "") -> None:
        now = time.time()
        await self.conn.execute(
            "UPDATE chunks SET status = ?, mapped_reads = ?, error_msg = ?, updated_at = ? WHERE id = ?",
            (status, mapped_reads, error_msg, now, chunk_id),
        )
        await self.conn.commit()

    async def get_chunks_by_sample(self, sample_id: str, status: str | None = None) -> list[ChunkRecord]:
        if status:
            cursor = await self.conn.execute(
                "SELECT * FROM chunks WHERE sample_id = ? AND status = ? ORDER BY created_at",
                (sample_id, status),
            )
        else:
            cursor = await self.conn.execute(
                "SELECT * FROM chunks WHERE sample_id = ? ORDER BY created_at",
                (sample_id,),
            )
        rows = await cursor.fetchall()
        return [ChunkRecord(**dict(row)) for row in rows]

    async def get_pending_chunks(self, sample_id: str | None = None) -> list[ChunkRecord]:
        if sample_id:
            cursor = await self.conn.execute(
                "SELECT * FROM chunks WHERE sample_id = ? AND status = 'PENDING' ORDER BY created_at",
                (sample_id,),
            )
        else:
            cursor = await self.conn.execute(
                "SELECT * FROM chunks WHERE status = 'PENDING' ORDER BY created_at"
            )
        rows = await cursor.fetchall()
        return [ChunkRecord(**dict(row)) for row in rows]

    async def add_sample(self, sample_id: str, condition: str, barcode: str | None = None,
                         fastq_path: str | None = None, bam_path: str | None = None) -> None:
        await self.conn.execute(
            """INSERT OR REPLACE INTO samples
               (sample_id, condition, barcode, fastq_path, bam_path, total_chunks, completed_chunks, total_mapped_reads)
               VALUES (?, ?, ?, ?, ?,
                       COALESCE((SELECT total_chunks FROM samples WHERE sample_id = ?), 0),
                       COALESCE((SELECT completed_chunks FROM samples WHERE sample_id = ?), 0),
                       COALESCE((SELECT total_mapped_reads FROM samples WHERE sample_id = ?), 0))""",
            (sample_id, condition, barcode, fastq_path, bam_path, sample_id, sample_id, sample_id),
        )
        await self.conn.commit()

    async def update_sample_progress(self, sample_id: str, completed_chunks: int, total_mapped_reads: int) -> None:
        await self.conn.execute(
            "UPDATE samples SET completed_chunks = ?, total_mapped_reads = ? WHERE sample_id = ?",
            (completed_chunks, total_mapped_reads, sample_id),
        )
        await self.conn.commit()

    async def get_sample(self, sample_id: str) -> SampleRecord | None:
        cursor = await self.conn.execute("SELECT * FROM samples WHERE sample_id = ?", (sample_id,))
        row = await cursor.fetchone()
        if row:
            return SampleRecord(**dict(row))
        return None

    async def get_all_samples(self) -> list[SampleRecord]:
        cursor = await self.conn.execute("SELECT * FROM samples ORDER BY sample_id")
        rows = await cursor.fetchall()
        return [SampleRecord(**dict(row)) for row in rows]

    async def add_checkpoint(self, sample_id: str, total_mapped_reads: int, checkpoint_num: int, deg_results_path: str | None = None) -> int:
        now = time.time()
        cursor = await self.conn.execute(
            "INSERT INTO checkpoints (sample_id, total_mapped_reads, checkpoint_num, deg_results_path, created_at) VALUES (?, ?, ?, ?, ?)",
            (sample_id, total_mapped_reads, checkpoint_num, deg_results_path, now),
        )
        await self.conn.commit()
        return cursor.lastrowid or 0

    async def get_checkpoints(self, sample_id: str) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(
            "SELECT * FROM checkpoints WHERE sample_id = ? ORDER BY checkpoint_num",
            (sample_id,),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def get_last_checkpoint(self, sample_id: str) -> dict[str, Any] | None:
        cursor = await self.conn.execute(
            "SELECT * FROM checkpoints WHERE sample_id = ? ORDER BY checkpoint_num DESC LIMIT 1",
            (sample_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_total_mapped_reads(self, sample_id: str) -> int:
        cursor = await self.conn.execute(
            "SELECT COALESCE(SUM(mapped_reads), 0) FROM chunks WHERE sample_id = ? AND status = 'DONE'",
            (sample_id,),
        )
        row = await cursor.fetchone()
        return row[0] if row else 0