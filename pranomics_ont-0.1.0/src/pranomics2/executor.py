from __future__ import annotations

import asyncio
import os
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Awaitable

from .config import PipelineConfig
from .env_manager import micromamba_run_async, get_env_bin_path, build_stage_env_async
from .registry import get_all_tools, ToolSpec
from .state import StateDB, ChunkRecord


LogCallback = Callable[[str], Awaitable[None]]


@dataclass
class ChunkResult:
    success: bool
    mapped_reads: int = 0
    error_msg: str = ""
    output_bam: Path | None = None


class ChunkExecutor:
    def __init__(self, config: PipelineConfig, state_db: StateDB, log_callback: LogCallback | None = None):
        self.config = config
        self.state_db = state_db
        self.log_callback = log_callback
        self._envs: dict[str, Path] = {}

    async def log(self, msg: str) -> None:
        if self.log_callback:
            await self.log_callback(msg)

    async def ensure_envs(self, progress: Callable[[str, int, int], Awaitable[None]] | None = None) -> None:
        for stage in ["qc", "align", "quant", "deg", "splice_enrich", "mods"]:
            stage_cfg = self.config.stages.get(stage)
            if stage_cfg and stage_cfg.enabled:
                env_path = await build_stage_env_async(stage, stage_cfg, self.config, progress)
                self._envs[stage] = env_path

    def get_env(self, stage: str) -> Path | None:
        return self._envs.get(stage)

    async def run_chunk(self, chunk: ChunkRecord) -> ChunkResult:
        await self.state_db.update_chunk_status(chunk.id, "RUNNING")
        await self.log(f"Processing chunk: {chunk.file_path}")

        file_path = Path(chunk.file_path)
        sample_id = chunk.sample_id

        try:
            if file_path.suffix in (".pod5",):
                return await self._run_basecall_chunk(chunk)
            elif file_path.suffix in (".fastq.gz", ".fq.gz"):
                return await self._run_fastq_chunk(chunk)
            elif file_path.suffix == ".bam":
                return await self._run_bam_chunk(chunk)
            else:
                return ChunkResult(success=False, error_msg=f"Unsupported file type: {file_path.suffix}")
        except Exception as e:
            await self.log(f"Chunk {chunk.id} failed: {e}")
            return ChunkResult(success=False, error_msg=str(e))

    async def _run_basecall_chunk(self, chunk: ChunkRecord) -> ChunkResult:
        stage = "basecall"
        tools = self.config.stages.get(stage, {}).tools or ["dorado"]
        spec = get_all_tools().get(stage, {}).get(tools[0])
        if not spec:
            return ChunkResult(success=False, error_msg="No basecall tool selected")

        env_path = self.get_env(stage)
        if not env_path:
            return ChunkResult(success=False, error_msg="Basecall env not built")

        if spec.is_binary_download:
            from .env_manager import DORADO_PATH
            binary = DORADO_PATH
        else:
            binary = get_env_bin_path(env_path, spec.binary_check or spec.name)

        if not binary or not binary.exists():
            return ChunkResult(success=False, error_msg=f"Binary not found: {spec.name}")

        input_path = Path(chunk.file_path)
        output_dir = self.config.output_dir / "basecall" / chunk.sample_id
        output_dir.mkdir(parents=True, exist_ok=True)

        cmd = [str(binary), "basecaller", "--input", str(input_path), "--output", str(output_dir)]
        await self.log(f"Running: {' '.join(shlex.quote(str(c)) for c in cmd)}")

        result = await micromamba_run_async(env_path, *cmd)
        if result.returncode != 0:
            return ChunkResult(success=False, error_msg=result.stderr)

        fastq_files = list(output_dir.glob("*.fastq.gz"))
        if fastq_files:
            await self.log(f"Basecalled {len(fastq_files)} FASTQ files")
        return ChunkResult(success=True)

    async def _run_fastq_chunk(self, chunk: ChunkRecord) -> ChunkResult:
        total_mapped = 0
        current_fastq = Path(chunk.file_path)
        sample_dir = self.config.output_dir / "samples" / chunk.sample_id
        sample_dir.mkdir(parents=True, exist_ok=True)

        qc_tools = self.config.stages.get("qc", {}).tools or []
        for tool_name in qc_tools:
            spec = get_all_tools()["qc"].get(tool_name)
            if not spec:
                continue
            env_path = self.get_env("qc")
            if not env_path:
                continue
            binary = get_env_bin_path(env_path, spec.binary_check or spec.name)
            if not binary:
                continue

            await self.log(f"Running QC: {tool_name} on {current_fastq.name}")
            if tool_name == "nanoplot":
                cmd = [str(binary), "--fastq", str(current_fastq), "-o", str(sample_dir / "nanoplot")]
            elif tool_name == "pycoqc":
                cmd = [str(binary), "-f", str(current_fastq), "-o", str(sample_dir / "pycoqc.html")]
            elif tool_name in ("chopper", "pychopper"):
                output_fastq = sample_dir / f"{current_fastq.stem}.{tool_name}.fastq.gz"
                cmd = [str(binary), "-i", str(current_fastq), "-o", str(output_fastq)]
                result = await micromamba_run_async(env_path, *cmd)
                if result.returncode == 0 and output_fastq.exists():
                    current_fastq = output_fastq
                continue

            result = await micromamba_run_async(env_path, *cmd)
            if result.returncode != 0:
                await self.log(f"QC {tool_name} failed: {result.stderr}")

        align_tools = self.config.stages.get("align", {}).tools or ["minimap2"]
        if "skip" not in align_tools:
            for tool_name in align_tools:
                spec = get_all_tools()["align"].get(tool_name)
                if not spec:
                    continue
                env_path = self.get_env("align")
                if not env_path:
                    continue
                binary = get_env_bin_path(env_path, spec.binary_check or spec.name)
                if not binary:
                    continue

                bam_out = sample_dir / f"{current_fastq.stem}.bam"
                if tool_name == "minimap2":
                    if not self.config.genome_fa:
                        return ChunkResult(success=False, error_msg="genome_fa not configured")
                    cmd = [
                        str(binary), "-ax", "splice", "-t", str(self.config.threads),
                        str(self.config.genome_fa), str(current_fastq)
                    ]
                    await self.log(f"Running alignment: {' '.join(shlex.quote(str(c)) for c in cmd)}")
                    proc = await asyncio.create_subprocess_exec(
                        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
                    )
                    stdout, stderr = await proc.communicate()
                    if proc.returncode != 0:
                        return ChunkResult(success=False, error_msg=stderr.decode())

                    samtools = get_env_bin_path(env_path, "samtools")
                    if samtools:
                        sort_cmd = [str(samtools), "sort", "-@", str(self.config.threads), "-o", str(bam_out), "-"]
                        sort_proc = await asyncio.create_subprocess_exec(
                            *sort_cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
                        )
                        _, stderr = await sort_proc.communicate(input=stdout)
                        if sort_proc.returncode != 0:
                            return ChunkResult(success=False, error_msg=stderr.decode())

                        index_cmd = [str(samtools), "index", str(bam_out)]
                        await asyncio.create_subprocess_exec(*index_cmd).wait()

                        total_mapped = await self._count_mapped_reads(samtools, bam_out)

                current_fastq = bam_out

        quant_tools = self.config.stages.get("quant", {}).tools or ["featurecounts"]
        for tool_name in quant_tools:
            spec = get_all_tools()["quant"].get(tool_name)
            if not spec:
                continue
            env_path = self.get_env("quant")
            if not env_path:
                continue
            binary = get_env_bin_path(env_path, spec.binary_check or spec.name)
            if not binary:
                continue

            await self.log(f"Running quantification: {tool_name}")
            if tool_name == "featurecounts":
                if not self.config.annotation_gtf:
                    return ChunkResult(success=False, error_msg="annotation_gtf not configured")
                counts_out = sample_dir / "counts.txt"
                cmd = [
                    str(binary), "-T", str(self.config.threads), "-a", str(self.config.annotation_gtf),
                    "-o", str(counts_out), "-t", "exon", "-g", "gene_id", str(current_fastq)
                ]
                result = await micromamba_run_async(env_path, *cmd)
                if result.returncode != 0:
                    await self.log(f"featureCounts failed: {result.stderr}")

        await self.log(f"Chunk {chunk.id} completed, mapped reads: {total_mapped}")
        return ChunkResult(success=True, mapped_reads=total_mapped, output_bam=current_fastq if current_fastq.suffix == ".bam" else None)

    async def _run_bam_chunk(self, chunk: ChunkRecord) -> ChunkResult:
        await self.log(f"Processing pre-aligned BAM: {chunk.file_path}")
        sample_dir = self.config.output_dir / "samples" / chunk.sample_id
        sample_dir.mkdir(parents=True, exist_ok=True)

        total_mapped = 0
        bam_path = Path(chunk.file_path)

        quant_tools = self.config.stages.get("quant", {}).tools or ["featurecounts"]
        for tool_name in quant_tools:
            spec = get_all_tools()["quant"].get(tool_name)
            if not spec:
                continue
            env_path = self.get_env("quant")
            if not env_path:
                continue
            binary = get_env_bin_path(env_path, spec.binary_check or spec.name)
            if not binary:
                continue

            await self.log(f"Running quantification: {tool_name} on BAM")
            if tool_name == "featurecounts":
                if not self.config.annotation_gtf:
                    return ChunkResult(success=False, error_msg="annotation_gtf not configured")
                counts_out = sample_dir / "counts.txt"
                cmd = [
                    str(binary), "-T", str(self.config.threads), "-a", str(self.config.annotation_gtf),
                    "-o", str(counts_out), "-t", "exon", "-g", "gene_id", str(bam_path)
                ]
                result = await micromamba_run_async(env_path, *cmd)
                if result.returncode != 0:
                    await self.log(f"featureCounts failed: {result.stderr}")

        samtools = get_env_bin_path(self.get_env("align"), "samtools") if self.get_env("align") else None
        if samtools:
            total_mapped = await self._count_mapped_reads(samtools, bam_path)

        return ChunkResult(success=True, mapped_reads=total_mapped, output_bam=bam_path)

    async def _count_mapped_reads(self, samtools: Path, bam_path: Path) -> int:
        try:
            proc = await asyncio.create_subprocess_exec(
                str(samtools), "view", "-c", "-F", "4", str(bam_path),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
            stdout, _ = await proc.communicate()
            if proc.returncode == 0:
                return int(stdout.decode().strip())
        except Exception:
            pass
        return 0


async def process_pending_chunks(
    config: PipelineConfig,
    state_db: StateDB,
    executor: ChunkExecutor,
    max_concurrent: int = 1,
) -> list[ChunkResult]:
    pending = await state_db.get_pending_chunks()
    if not pending:
        return []

    semaphore = asyncio.Semaphore(max_concurrent)
    results = []

    async def process_one(chunk: ChunkRecord) -> ChunkResult:
        async with semaphore:
            result = await executor.run_chunk(chunk)
            if result.success:
                await state_db.update_chunk_status(chunk.id, "DONE", result.mapped_reads)
            else:
                await state_db.update_chunk_status(chunk.id, "FAILED", 0, result.error_msg)
            return result

    tasks = [process_one(chunk) for chunk in pending]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    final_results = []
    for i, r in enumerate(results):
        if isinstance(r, Exception):
            await state_db.update_chunk_status(pending[i].id, "FAILED", 0, str(r))
            final_results.append(ChunkResult(success=False, error_msg=str(r)))
        else:
            final_results.append(r)

    return final_results