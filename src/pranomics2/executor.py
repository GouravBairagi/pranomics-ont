from __future__ import annotations

import asyncio
import os
import re
import shlex
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Awaitable, Optional, List, Tuple

from .config import PipelineConfig
from .env_manager import micromamba_run_async, get_env_bin_path, build_stage_env_async
from .registry import get_all_tools, ToolSpec
from .state import StateDB, ChunkRecord


def detect_annotation_format(annotation_path: Path) -> tuple[str, str]:
    """Detect annotation format and return (feature_type, gene_id_attr).

    Returns:
        - For standard GTF (Ensembl/GENCODE): ("exon", "gene_id")
        - For NCBI RefSeq GFF3: ("gene", "ID")
    """
    try:
        with annotation_path.open() as f:
            for _ in range(10):
                line = f.readline()
                if not line:
                    break
                if line.startswith("##gff-version 3"):
                    return ("gene", "ID")
                if line.startswith("#") or line.strip() == "":
                    continue
                # Check for gene_id in first feature line
                if "gene_id" in line:
                    return ("exon", "gene_id")
    except Exception:
        pass
    # Default to standard GTF
    return ("exon", "gene_id")


LogCallback = Callable[[str], Awaitable[None]]


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    max_retries: int = 2
    base_delay: float = 5.0  # seconds
    max_delay: float = 60.0
    backoff_factor: float = 2.0


@dataclass
class ErrorDiagnosis:
    """Structured error diagnosis with user-friendly guidance."""
    error_type: str
    original_error: str
    likely_cause: str
    suggested_fix: str
    is_retryable: bool
    documentation_url: str = ""


class ErrorAnalyzer:
    """Analyzes tool execution errors and provides actionable diagnostics."""

    # Common error patterns and their diagnoses
    ERROR_PATTERNS: list[tuple[re.Pattern, str, str, str, bool]] = [
        # File not found / path issues
        (re.compile(r"(?i)no such file or directory|file not found"),
         "Missing input file",
         "The input file path does not exist or is not accessible",
         "Check that the input file path exists and is readable. Verify the watch_dir path in config.",
         True),

        # Permission errors
        (re.compile(r"(?i)permission denied|access denied"),
         "Permission denied",
         "Insufficient permissions to read/write files",
         "Check file/directory permissions. Ensure the user has read/write access to data/ and output/ directories.",
         True),

        # Out of memory / disk space
        (re.compile(r"(?i)out of memory|no space left|disk full|insufficient disk"),
         "Resource exhaustion",
         "Insufficient memory or disk space",
         "Free up disk space (need >50GB). Check available RAM. Consider reducing thread count.",
         True),

        # Binary not found
        (re.compile(r"(?i)command not found|executable not found|no such file|binary not found"),
         "Missing binary/tool",
         "Required tool binary not found in environment",
         "Run 'pranomics2 env' to build environments. Check if micromamba/conda is installed.",
         True),

        # Configuration issues
        (re.compile(r"(?i)genome_fa not configured|annotation_gtf not configured|reference not configured"),
         "Missing configuration",
         "Required reference files not configured",
         "Run 'pranomics2 init' or 'pranomics2 setup' to configure genome_fa and annotation_gtf paths.",
         True),

        # Conda/mamba issues
        (re.compile(r"(?i)conda.*not found|micromamba.*not found|conda.*activate.*fail"),
         "Conda/mamba not available",
         "Conda/mamba environment management not working",
         "Install micromamba or conda. Ensure it's in PATH. Run 'pranomics2 init' to auto-install micromamba.",
         True),

        # Disk space
        (re.compile(r"(?i)no space left on device|disk quota exceeded"),
         "Disk full",
         "No disk space available",
         "Free up disk space. Check 'df -h'. Clean old results in output/ or temp files.",
         True),

        # Network/download issues
        (re.compile(r"(?i)connection.*timeout|download.*fail|network.*unreachable|dns.*fail"),
         "Network/download failure",
         "Failed to download required files",
         "Check internet connection. Verify firewall/proxy settings. Retry may succeed.",
         True),

        # Tool-specific: minimap2 errors
        (re.compile(r"(?i)minimap2.*fail|minimap2.*error|segmentation fault.*minimap2"),
         "Minimap2 alignment failed",
         "Minimap2 crashed during alignment",
         "Check genome FASTA format. Ensure valid FASTA. Try reducing thread count. Check available RAM.",
         True),

        # Tool-specific: featureCounts
        (re.compile(r"(?i)featurecounts.*fail|featurecounts.*error|featurecounts.*invalid"),
         "featureCounts failed",
         "featureCounts failed during quantification",
         "Check GTF annotation format. Ensure gene_id attribute exists. Check chromosome names match between GTF and BAM.",
         True),

        # DESeq2/R errors
        (re.compile(r"(?i)deseq2.*fail|rscript.*fail|r.*error|could not find function"),
         "R/DESeq2 error",
         "R script or DESeq2 failed",
         "Check R installation. Ensure DESeq2/apeglm packages installed in R env. Run 'pranomics2 env' to rebuild R env.",
         True),

        # Permission denied
        (re.compile(r"(?i)permission denied|access denied|read-only filesystem"),
         "Permission denied",
         "Insufficient file/directory permissions",
         "Check directory permissions. Ensure user owns data/ and output/ directories. Run with appropriate user.",
         True),

        # Segmentation fault / crash
        (re.compile(r"(?i)segmentation fault|segfault|core dumped|aborted"),
         "Tool crashed (segfault)",
         "Tool crashed unexpectedly - likely memory issue or bug",
         "Reduce thread count. Check available RAM. Update tool version. May be a known bug in tool version.",
         True),
    ]

    def __init__(self):
        pass

    def analyze(self, error_message: str, tool_name: str = "", stage: str = "") -> "ErrorDiagnosis":
        """Analyze an error message and return structured diagnosis."""
        error_lower = str(error_message).lower()
        tool_stage = f"{tool_name}/{stage}" if tool_name or stage else ""

        for pattern, error_type, likely_cause, suggested_fix, retryable in self.ERROR_PATTERNS:
            if pattern.search(error_message):
                return ErrorDiagnosis(
                    error_type=error_type,
                    original_error=error_message[:500],  # truncate long errors
                    likely_cause=f"{likely_cause} (in {tool_stage})" if tool_stage else likely_cause,
                    suggested_fix=suggested_fix,
                    is_retryable=retryable,
                    documentation_url=self._get_doc_url(error_type)
                )

        # Unknown error - default diagnosis
        return ErrorDiagnosis(
            error_type="Unknown Error",
            original_error=error_message[:500],
            likely_cause=f"Unrecognized error in {tool_stage}",
            suggested_fix="Check the full error log. Search the error message online. Report issue if persistent.",
            is_retryable=False,
            documentation_url="https://github.com/pranomics/pranomics2/issues"
        )

    def _get_doc_url(self, error_type: str) -> str:
        """Get documentation URL for error type."""
        urls = {
            "Missing input file": "https://pranomics.readthedocs.io/troubleshooting#missing-files",
            "Permission denied": "https://pranomics.readthedocs.io/troubleshooting#permissions",
            "Resource exhaustion": "https://pranomics.readthedocs.io/troubleshooting#resources",
            "Missing binary/tool": "https://pranomics.readthedocs.io/setup#environments",
            "Missing configuration": "https://pranomics.readthedocs.io/configuration",
            "Conda/mamba issues": "https://pranomics.readthedocs.io/setup#conda",
            "Disk full": "https://pranomics.readthedocs.io/troubleshooting#disk-space",
            "Network/download failure": "https://pranomics.readthedocs.io/troubleshooting#network",
            "Minimap2 alignment failed": "https://pranomics.readthedocs.io/tools#minimap2",
            "featureCounts failed": "https://pranomics.readthedocs.io/tools#featurecounts",
            "R/DESeq2 error": "https://pranomics.readthedocs.io/tools#deseq2",
            "Permission denied": "https://pranomics.readthedocs.io/troubleshooting#permissions",
            "Tool crashed (segfault)": "https://pranomics.readthedocs.io/troubleshooting#crashes",
        }
        return urls.get(error_type, "https://pranomics.readthedocs.io/troubleshooting")


# Global error analyzer instance
ERROR_ANALYZER = ErrorAnalyzer()


@dataclass
class ChunkResult:
    success: bool
    mapped_reads: int = 0
    error_msg: str = ""
    output_bam: Path | None = None


class ChunkExecutor:
    def __init__(self, config: PipelineConfig, state_db: StateDB, log_callback: LogCallback | None = None, retry_config: RetryConfig | None = None):
        self.config = config
        self.state_db = state_db
        self.log_callback = log_callback
        self._envs: dict[str, Path] = {}
        self.retry_config = retry_config or RetryConfig()

    async def log(self, msg: str) -> None:
        if self.log_callback:
            result = self.log_callback(msg)
            if asyncio.iscoroutine(result):
                await result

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

        # Execute with retry logic
        return await self._execute_with_retry(chunk, self._execute_chunk)

    async def _execute_chunk(self, chunk: ChunkRecord) -> ChunkResult:
        """Execute chunk without retry logic - actual execution."""
        file_path = Path(chunk.file_path)
        sample_id = chunk.sample_id

        filename = file_path.name.lower()
        if filename.endswith(".pod5"):
            return await self._run_basecall_chunk(chunk)
        elif filename.endswith((".fastq.gz", ".fq.gz", ".fastq", ".fq")):
            return await self._run_fastq_chunk(chunk)
        elif filename.endswith(".bam"):
            return await self._run_bam_chunk(chunk)
        else:
            return ChunkResult(success=False, error_msg=f"Unsupported file type: {file_path.suffix}")

    async def _execute_with_retry(self, chunk: ChunkRecord, executor_func) -> ChunkResult:
        """Execute chunk with retry logic and error analysis."""
        last_error = None

        for attempt in range(self.retry_config.max_retries + 1):
            try:
                if attempt > 0:
                    delay = min(
                        self.retry_config.base_delay * (self.retry_config.backoff_factor ** (attempt - 1)),
                        self.retry_config.max_delay
                    )
                    await self.log(f"Retry attempt {attempt}/{self.retry_config.max_retries} for chunk {chunk.id} after {delay:.1f}s...")
                    await asyncio.sleep(delay)

                result = await self._execute_chunk(chunk)

                if result.success:
                    if attempt > 0:
                        await self.log(f"Chunk {chunk.id} succeeded on retry attempt {attempt}")
                    return result

                # Analyze error
                last_error = result.error_msg
                diagnosis = ERROR_ANALYZER.analyze(last_error, "", "")

                await self.log(f"Chunk {chunk.id} attempt {attempt + 1} failed: {diagnosis.error_type} - {diagnosis.likely_cause}")
                await self.log(f"Suggested fix: {diagnosis.suggested_fix}")

                if not diagnosis.is_retryable or attempt == self.retry_config.max_retries:
                    break

            except Exception as e:
                last_error = str(e)
                diagnosis = ERROR_ANALYZER.analyze(last_error, "", "")
                await self.log(f"Chunk {chunk.id} attempt {attempt + 1} exception: {diagnosis.likely_cause}")

                if not diagnosis.is_retryable or attempt == self.retry_config.max_retries:
                    break

                await self.log(f"Retrying in {self.retry_config.base_delay * (self.retry_config.backoff_factor ** attempt):.1f}s...")
                await asyncio.sleep(min(
                    self.retry_config.base_delay * (self.retry_config.backoff_factor ** attempt),
                    self.retry_config.max_delay
                ))

        # All retries exhausted
        await self.log(f"Chunk {chunk.id} failed after {self.retry_config.max_retries + 1} attempts")
        await self.state_db.update_chunk_status(chunk.id, "FAILED", 0, last_error or "Unknown error")
        return ChunkResult(success=False, error_msg=last_error or "Max retries exceeded")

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
                        # Use memory limit to avoid OOM (500MB per thread)
                        mem_per_thread = "500M"
                        sort_cmd = [str(samtools), "sort", "-@", str(self.config.threads), "-m", mem_per_thread, "-o", str(bam_out), "-"]
                        sort_proc = await asyncio.create_subprocess_exec(
                            *sort_cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
                        )
                        _, stderr = await sort_proc.communicate(input=stdout)
                        if sort_proc.returncode != 0:
                            return ChunkResult(success=False, error_msg=stderr.decode())

                        index_proc = await asyncio.create_subprocess_exec(str(samtools), "index", str(bam_out))
                        await index_proc.wait()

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
                # Use unique counts file per chunk for aggregation
                chunk_stem = Path(chunk.file_path).stem
                counts_out = sample_dir / f"counts_{chunk_stem}.txt"
                feature_type, gene_attr = detect_annotation_format(self.config.annotation_gtf)
                cmd = [
                    str(binary), "-T", str(self.config.threads), "-a", str(self.config.annotation_gtf),
                    "-o", str(counts_out), "-t", feature_type, "-g", gene_attr, str(current_fastq)
                ]
                await self.log(f"featureCounts: using -t {feature_type} -g {gene_attr}")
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
                feature_type, gene_attr = detect_annotation_format(self.config.annotation_gtf)
                cmd = [
                    str(binary), "-T", str(self.config.threads), "-a", str(self.config.annotation_gtf),
                    "-o", str(counts_out), "-t", feature_type, "-g", gene_attr, str(bam_path)
                ]
                await self.log(f"featureCounts: using -t {feature_type} -g {gene_attr}")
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