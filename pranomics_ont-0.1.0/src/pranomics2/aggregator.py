from __future__ import annotations

import asyncio
import csv
import os
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Awaitable

import pandas as pd

from .config import PipelineConfig
from .state import StateDB
from .env_manager import micromamba_run_async, get_env_bin_path


LogCallback = Callable[[str], Awaitable[None]]


@dataclass
class AggregationResult:
    master_gene_counts: Path
    master_transcript_counts: Path | None
    watch_genes_cpm: dict[str, float]
    deg_triggered: bool
    checkpoint_num: int


class CountAggregator:
    def __init__(self, config: PipelineConfig, state_db: StateDB, log_callback: LogCallback | None = None):
        self.config = config
        self.state_db = state_db
        self.log_callback = log_callback
        self._last_checkpoint_reads: dict[str, int] = {}

    async def log(self, msg: str) -> None:
        if self.log_callback:
            await self.log_callback(msg)

    async def aggregate_sample(self, sample_id: str) -> AggregationResult:
        sample = await self.state_db.get_sample(sample_id)
        if not sample:
            return AggregationResult(
                master_gene_counts=Path(""),
                master_transcript_counts=None,
                watch_genes_cpm={},
                deg_triggered=False,
                checkpoint_num=0,
            )

        sample_dir = self.config.output_dir / "samples" / sample_id
        counts_files = list(sample_dir.glob("*.counts.txt")) + list(sample_dir.glob("counts.txt"))

        gene_counts = defaultdict(int)
        transcript_counts: dict[str, int] = {}

        for cf in counts_files:
            await self._parse_counts(cf, gene_counts, transcript_counts)

        master_gene_path = self.config.output_dir / "master_gene_counts.tsv"
        master_tx_path = self.config.output_dir / "master_transcript_counts.tsv"

        await self._write_master_counts(gene_counts, master_gene_path, sample_id)
        if transcript_counts:
            await self._write_master_counts(transcript_counts, master_tx_path, sample_id, is_transcript=True)

        total_mapped = await self.state_db.get_total_mapped_reads(sample_id)
        watch_cpm = await self._compute_watch_cpm(gene_counts, total_mapped)

        last_checkpoint = self._last_checkpoint_reads.get(sample_id, 0)
        checkpoint_num = await self._get_checkpoint_num(sample_id)
        deg_triggered = total_mapped >= last_checkpoint + self.config.deg_checkpoint_threshold

        if deg_triggered:
            self._last_checkpoint_reads[sample_id] = total_mapped
            await self.log(f"DEG checkpoint triggered for {sample_id}: {total_mapped} mapped reads (threshold: {self.config.deg_checkpoint_threshold})")
            await self.state_db.add_checkpoint(sample_id, total_mapped, checkpoint_num + 1)

        return AggregationResult(
            master_gene_counts=master_gene_path,
            master_transcript_counts=master_tx_path if transcript_counts else None,
            watch_genes_cpm=watch_cpm,
            deg_triggered=deg_triggered,
            checkpoint_num=checkpoint_num + 1 if deg_triggered else checkpoint_num,
        )

    async def _parse_counts(self, counts_file: Path, gene_counts: dict[str, int], transcript_counts: dict[str, int]) -> None:
        try:
            with counts_file.open("r") as f:
                for line in f:
                    if line.startswith("#") or line.startswith("Geneid"):
                        continue
                    parts = line.strip().split("\t")
                    if len(parts) >= 7:
                        gene_id = parts[0]
                        count = int(parts[6])
                        gene_counts[gene_id] += count
                    elif len(parts) >= 2:
                        gene_id = parts[0]
                        count = int(parts[1])
                        gene_counts[gene_id] += count
        except Exception as e:
            await self.log(f"Failed to parse {counts_file}: {e}")

    async def _write_master_counts(
        self, counts: dict[str, int], out_path: Path, sample_id: str, is_transcript: bool = False
    ) -> None:
        existing: dict[str, dict[str, int]] = {}
        if out_path.exists():
            try:
                df = pd.read_csv(out_path, sep="\t", index_col=0)
                existing = df.to_dict(orient="index")
            except Exception:
                pass

        if sample_id not in existing:
            existing[sample_id] = {}

        existing[sample_id].update(counts)

        df = pd.DataFrame.from_dict(existing, orient="index").fillna(0).astype(int)
        df.to_csv(out_path, sep="\t")

    async def _compute_watch_cpm(self, gene_counts: dict[str, int], total_mapped: int) -> dict[str, float]:
        if total_mapped == 0:
            return {gene: 0.0 for gene in self.config.watch_genes}

        cpm_factor = 1_000_000 / total_mapped
        result = {}
        for gene in self.config.watch_genes:
            count = gene_counts.get(gene, 0)
            result[gene] = round(count * cpm_factor, 2)
        return result

    async def _get_checkpoint_num(self, sample_id: str) -> int:
        checkpoints = await self.state_db.get_checkpoints(sample_id)
        return len(checkpoints)

    async def compute_deg_rank_stability(self, sample_id: str) -> float:
        checkpoints = await self.state_db.get_checkpoints(sample_id)
        if len(checkpoints) < 2:
            return 1.0

        last_two = checkpoints[-2:]
        deg_sets = []
        for cp in last_two:
            if cp.get("deg_results_path"):
                try:
                    df = pd.read_csv(cp["deg_results_path"], sep="\t")
                    top50 = set(df.nsmallest(50, "padj")["gene_id"].tolist())
                    deg_sets.append(top50)
                except Exception:
                    pass

        if len(deg_sets) == 2:
            intersection = deg_sets[0] & deg_sets[1]
            union = deg_sets[0] | deg_sets[1]
            return len(intersection) / len(union) if union else 1.0
        return 1.0

    async def compute_gene_saturation(self, sample_id: str) -> float:
        checkpoints = await self.state_db.get_checkpoints(sample_id)
        if len(checkpoints) < 2:
            return 0.0

        last_two = checkpoints[-2:]
        genes_detected = []
        for cp in last_two:
            if cp.get("deg_results_path"):
                try:
                    df = pd.read_csv(cp["deg_results_path"], sep="\t")
                    detected = set(df[df["baseMean"] > 0]["gene_id"].tolist())
                    genes_detected.append(detected)
                except Exception:
                    pass

        if len(genes_detected) == 2:
            intersection = genes_detected[0] & genes_detected[1]
            union = genes_detected[0] | genes_detected[1]
            return len(intersection) / len(union) if union else 0.0
        return 0.0


async def run_r_deg_checkpoint(
    config: PipelineConfig,
    sample_id: str,
    counts_path: Path,
    samplesheet: Path,
    method: str = "deseq2",
    out_dir: Path | None = None,
    log_callback: LogCallback | None = None,
) -> Path | None:
    if out_dir is None:
        out_dir = config.output_dir / "deg_checkpoints" / sample_id
    out_dir.mkdir(parents=True, exist_ok=True)

    r_script = Path(__file__).parent / "r_scripts" / "run_deg.R"
    if not r_script.exists():
        if log_callback:
            await log_callback(f"R script not found: {r_script}")
        return None

    env_path = Path.home() / ".pranomics2" / "envs" / "pranomics2-deg-deseq2"
    if not env_path.exists():
        env_path = Path.home() / ".pranomics2" / "envs" / "pranomics2-r_bio-deseq2"

    r_binary = get_env_bin_path(env_path, "Rscript")
    if not r_binary:
        if log_callback:
            await log_callback("Rscript not found in deg env")
        return None

    cmd = [
        str(r_binary), str(r_script),
        "--counts", str(counts_path),
        "--samplesheet", str(samplesheet),
        "--method", method,
        "--outdir", str(out_dir),
    ]

    if log_callback:
        await log_callback(f"Running DEG checkpoint: {' '.join(cmd)}")

    try:
        result = await micromamba_run_async(env_path, *cmd)
        if result.returncode != 0:
            if log_callback:
                await log_callback(f"DEG checkpoint failed: {result.stderr}")
            return None

        deg_file = out_dir / f"{method}_significant_degs.tsv"
        if deg_file.exists():
            return deg_file
    except Exception as e:
        if log_callback:
            await log_callback(f"DEG checkpoint error: {e}")

    return None


async def run_r_isoform_checkpoint(
    config: PipelineConfig,
    sample_id: str,
    counts_path: Path,
    samplesheet: Path,
    out_dir: Path | None = None,
    log_callback: LogCallback | None = None,
) -> Path | None:
    if out_dir is None:
        out_dir = config.output_dir / "isoform_checkpoints" / sample_id
    out_dir.mkdir(parents=True, exist_ok=True)

    r_script = Path(__file__).parent / "r_scripts" / "run_isoforms.R"
    if not r_script.exists():
        if log_callback:
            await log_callback(f"R script not found: {r_script}")
        return None

    env_path = Path.home() / ".pranomics2" / "envs" / "pranomics2-splice_enrich-iswitch"
    r_binary = get_env_bin_path(env_path, "Rscript")
    if not r_binary:
        if log_callback:
            await log_callback("Rscript not found in splice_enrich env")
        return None

    cmd = [
        str(r_binary), str(r_script),
        "--counts", str(counts_path),
        "--samplesheet", str(samplesheet),
        "--outdir", str(out_dir),
    ]

    if log_callback:
        await log_callback(f"Running isoform checkpoint: {' '.join(cmd)}")

    try:
        result = await micromamba_run_async(env_path, *cmd)
        if result.returncode != 0:
            if log_callback:
                await log_callback(f"Isoform checkpoint failed: {result.stderr}")
            return None

        return out_dir
    except Exception as e:
        if log_callback:
            await log_callback(f"Isoform checkpoint error: {e}")

    return None