from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psutil

from .registry import ToolSpec, get_all_tools


@dataclass(slots=True)
class SystemInfo:
    os: str
    arch: str
    python_version: str
    cpu_count: int
    cpu_freq_mhz: float | None
    total_ram_gb: float
    available_ram_gb: float
    disk_total_gb: float
    disk_free_gb: float
    gpu_info: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class RefCheck:
    fasta_path: Path
    gtf_path: Path
    chr_prefix_match: bool
    fasta_chromosomes: list[str] = field(default_factory=list)
    gtf_chromosomes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class EnvCheck:
    stage: str
    tool: str
    binary: str
    found: bool
    path: str | None
    version: str | None
    error: str | None


def get_system_info() -> SystemInfo:
    cpu_freq = psutil.cpu_freq()
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")

    warnings = []
    if disk.free / (1024**3) < 50:
        warnings.append(f"Low disk space: {disk.free / (1024**3):.1f} GB free (< 50 GB)")

    gpu_info = []
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            for line in result.stdout.strip().split("\n"):
                if line.strip():
                    name, mem_total, driver = line.split(", ")
                    gpu_info.append(
                        {
                            "name": name.strip(),
                            "memory_mb": int(mem_total.strip()),
                            "driver_version": driver.strip(),
                        }
                    )
    except (FileNotFoundError, subprocess.TimeoutExpired, ValueError):
        pass

    return SystemInfo(
        os=platform.system(),
        arch=platform.machine(),
        python_version=sys.version.split()[0],
        cpu_count=psutil.cpu_count(logical=True) or 1,
        cpu_freq_mhz=cpu_freq.current if cpu_freq else None,
        total_ram_gb=round(mem.total / (1024**3), 2),
        available_ram_gb=round(mem.available / (1024**3), 2),
        disk_total_gb=round(disk.total / (1024**3), 2),
        disk_free_gb=round(disk.free / (1024**3), 2),
        gpu_info=gpu_info,
        warnings=warnings,
    )


def check_fasta_gtf_match(fasta_path: Path, gtf_path: Path) -> RefCheck:
    errors: list[str] = []
    warnings: list[str] = []
    fasta_chroms: list[str] = []
    gtf_chroms: list[str] = []

    try:
        with fasta_path.open("r") as f:
            for line in f:
                if line.startswith(">"):
                    chrom = line[1:].split()[0]
                    fasta_chroms.append(chrom)
    except Exception as e:
        errors.append(f"Failed to parse FASTA: {e}")

    try:
        with gtf_path.open("r") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                parts = line.strip().split("\t")
                if len(parts) >= 1:
                    gtf_chroms.append(parts[0])
    except Exception as e:
        errors.append(f"Failed to parse GTF: {e}")

    fasta_set = set(fasta_chroms)
    gtf_set = set(gtf_chroms)

    has_chr_fasta = any(c.startswith("chr") for c in fasta_set)
    has_chr_gtf = any(c.startswith("chr") for c in gtf_set)

    chr_prefix_match = has_chr_fasta == has_chr_gtf

    if not chr_prefix_match:
        errors.append(
            f"Chromosome prefix mismatch: FASTA has 'chr'={has_chr_fasta}, GTF has 'chr'={has_chr_gtf}"
        )

    if fasta_set != gtf_set:
        missing_in_gtf = fasta_set - gtf_set
        missing_in_fasta = gtf_set - fasta_set
        if missing_in_gtf:
            warnings.append(f"Chromosomes in FASTA but not GTF: {sorted(missing_in_gtf)[:10]}")
        if missing_in_fasta:
            warnings.append(f"Chromosomes in GTF but not FASTA: {sorted(missing_in_fasta)[:10]}")

    return RefCheck(
        fasta_path=fasta_path,
        gtf_path=gtf_path,
        chr_prefix_match=chr_prefix_match,
        fasta_chromosomes=sorted(fasta_chroms),
        gtf_chromosomes=sorted(gtf_chroms),
        errors=errors,
        warnings=warnings,
    )


def check_env_binary(spec: ToolSpec, env_path: Path) -> EnvCheck:
    binary = spec.binary_check or spec.name
    bin_path = env_path / "bin" / binary

    if not bin_path.exists():
        if platform.system() == "Windows":
            bin_path = env_path / "Scripts" / f"{binary}.exe"
    if not bin_path.exists():
        return EnvCheck(
            stage="",
            tool=spec.name,
            binary=binary,
            found=False,
            path=None,
            version=None,
            error=f"Binary not found at {bin_path}",
        )

    try:
        result = subprocess.run(
            [str(bin_path), spec.version_flag],
            capture_output=True,
            text=True,
            timeout=10,
        )
        version = result.stdout.strip() or result.stderr.strip()
        return EnvCheck(
            stage="",
            tool=spec.name,
            binary=binary,
            found=True,
            path=str(bin_path),
            version=version.split("\n")[0] if version else "unknown",
            error=None,
        )
    except Exception as e:
        return EnvCheck(
            stage="",
            tool=spec.name,
            binary=binary,
            found=True,
            path=str(bin_path),
            version=None,
            error=f"Failed to run version check: {e}",
        )


def verify_stage_envs(selected: dict[str, list[str]], env_root: Path) -> list[EnvCheck]:
    results: list[EnvCheck] = []
    all_tools = get_all_tools()

    for stage, tools in selected.items():
        stage_env = env_root / stage
        for tool_name in tools:
            spec = all_tools.get(stage, {}).get(tool_name)
            if not spec:
                results.append(
                    EnvCheck(
                        stage=stage,
                        tool=tool_name,
                        binary=tool_name,
                        found=False,
                        path=None,
                        version=None,
                        error=f"Unknown tool: {tool_name}",
                    )
                )
                continue
            check = check_env_binary(spec, stage_env)
            check.stage = stage
            results.append(check)

    return results


def run_doctor(
    fasta: Path | None = None,
    gtf: Path | None = None,
    selected: dict[str, list[str]] | None = None,
    env_root: Path | None = None,
) -> dict[str, Any]:
    info = get_system_info()

    if selected and "basecall" in selected and "dorado" in selected["basecall"]:
        if not info.gpu_info:
            info.warnings.append("Dorado selected but no NVIDIA GPU detected (nvidia-smi not found or no GPUs)")

    ref_check = None
    if fasta and gtf:
        ref_check = check_fasta_gtf_match(fasta, gtf)

    env_checks = []
    if selected and env_root:
        env_checks = verify_stage_envs(selected, env_root)

    return {
        "system": info,
        "reference": ref_check,
        "environments": env_checks,
    }