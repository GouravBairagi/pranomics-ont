from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.table import Table
from rich.panel import Panel

console = Console()

COST_DIR = Path.home() / ".pranomics2" / "costs"
COST_FILE = COST_DIR / "usage.json"


@dataclass
class ResourceUsage:
    stage: str
    tool: str
    start_time: float
    end_time: float = 0
    cpu_seconds: float = 0
    gpu_seconds: float = 0
    memory_mb: float = 0
    disk_mb: float = 0
    exit_code: int = 0

    @property
    def duration_seconds(self) -> float:
        return self.end_time - self.start_time if self.end_time else 0

    @property
    def cpu_hours(self) -> float:
        return self.cpu_seconds / 3600

    @property
    def gpu_hours(self) -> float:
        return self.gpu_seconds / 3600


@dataclass
class RunRecord:
    run_id: str
    start_time: float
    end_time: float = 0
    config_hash: str = ""
    samples: int = 0
    preset: str = ""
    stages: dict[str, ResourceUsage] = field(default_factory=dict)
    total_cpu_hours: float = 0
    total_gpu_hours: float = 0
    estimated_cost_usd: float = 0

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "config_hash": self.config_hash,
            "samples": self.samples,
            "preset": self.preset,
            "stages": {k: asdict(v) for k, v in self.stages.items()},
            "total_cpu_hours": self.total_cpu_hours,
            "total_gpu_hours": self.total_gpu_hours,
            "estimated_cost_usd": self.estimated_cost_usd,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "RunRecord":
        record = cls(
            run_id=data["run_id"],
            start_time=data["start_time"],
            end_time=data["end_time"],
            config_hash=data.get("config_hash", ""),
            samples=data.get("samples", 0),
            preset=data.get("preset", ""),
            total_cpu_hours=data.get("total_cpu_hours", 0),
            total_gpu_hours=data.get("total_gpu_hours", 0),
            estimated_cost_usd=data.get("estimated_cost_usd", 0),
        )
        record.stages = {k: ResourceUsage(**v) for k, v in data.get("stages", {}).items()}
        return record


# Cloud pricing (USD/hour, approximate 2024)
CLOUD_PRICING = {
    "aws": {
        "cpu": 0.045,      # per vCPU-hour (t3.medium)
        "gpu": 0.90,       # per GPU-hour (T4)
        "memory_gb": 0.005, # per GB-hour
    },
    "gcp": {
        "cpu": 0.031,
        "gpu": 0.75,
        "memory_gb": 0.004,
    },
    "azure": {
        "cpu": 0.040,
        "gpu": 0.85,
        "memory_gb": 0.005,
    },
    "local": {
        "cpu": 0.0,        # No marginal cost
        "gpu": 0.0,
        "memory_gb": 0.0,
    },
}

DEFAULT_PROVIDER = "local"


class CostTracker:
    """Track resource usage and costs for pipeline runs."""

    def __init__(self, provider: str = DEFAULT_PROVIDER):
        self.provider = provider
        self.current_run: Optional[RunRecord] = None
        COST_DIR.mkdir(parents=True, exist_ok=True)

    def start_run(self, run_id: str, config_hash: str, samples: int, preset: str) -> RunRecord:
        """Start tracking a new run."""
        self.current_run = RunRecord(
            run_id=run_id,
            start_time=time.time(),
            config_hash=config_hash,
            samples=samples,
            preset=preset,
        )
        return self.current_run

    def start_stage(self, stage: str, tool: str) -> ResourceUsage:
        """Start tracking a stage."""
        if not self.current_run:
            raise RuntimeError("No active run. Call start_run() first.")

        usage = ResourceUsage(stage=stage, tool=tool, start_time=time.time())
        self.current_run.stages[stage] = usage
        return usage

    def end_stage(self, stage: str, exit_code: int = 0, cpu_seconds: float = 0,
                  gpu_seconds: float = 0, memory_mb: float = 0) -> None:
        """End tracking a stage."""
        if not self.current_run or stage not in self.current_run.stages:
            return

        usage = self.current_run.stages[stage]
        usage.end_time = time.time()
        usage.exit_code = exit_code
        usage.cpu_seconds = cpu_seconds or usage.duration_seconds
        usage.gpu_seconds = gpu_seconds
        usage.memory_mb = memory_mb

    def end_run(self) -> RunRecord:
        """End the current run and calculate costs."""
        if not self.current_run:
            raise RuntimeError("No active run.")

        self.current_run.end_time = time.time()

        # Calculate totals
        total_cpu = sum(s.cpu_hours for s in self.current_run.stages.values())
        total_gpu = sum(s.gpu_hours for s in self.current_run.stages.values())

        self.current_run.total_cpu_hours = total_cpu
        self.current_run.total_gpu_hours = total_gpu

        # Estimate cost
        pricing = CLOUD_PRICING.get(self.provider, CLOUD_PRICING["local"])
        self.current_run.estimated_cost_usd = (
            total_cpu * pricing["cpu"] +
            total_gpu * pricing["gpu"]
        )

        # Save
        self._save_run(self.current_run)

        return self.current_run

    def _save_run(self, run: RunRecord) -> None:
        """Save run to history."""
        history = self.load_history()
        history.append(run.to_dict())

        # Keep last 100 runs
        if len(history) > 100:
            history = history[-100:]

        with COST_FILE.open("w") as f:
            json.dump(history, f, indent=2)

    def load_history(self) -> list[dict]:
        """Load run history."""
        if not COST_FILE.exists():
            return []
        with COST_FILE.open() as f:
            return json.load(f)

    def get_summary(self, last_n: int = 10) -> dict:
        """Get cost summary."""
        history = self.load_history()[-last_n:]

        total_cpu = sum(r["total_cpu_hours"] for r in history)
        total_gpu = sum(r["total_gpu_hours"] for r in history)
        total_cost = sum(r["estimated_cost_usd"] for r in history)
        total_runs = len(history)
        total_samples = sum(r["samples"] for r in history)

        return {
            "provider": self.provider,
            "runs": total_runs,
            "samples": total_samples,
            "cpu_hours": total_cpu,
            "gpu_hours": total_gpu,
            "cost_usd": total_cost,
            "avg_cost_per_run": total_cost / total_runs if total_runs else 0,
            "avg_cost_per_sample": total_cost / total_samples if total_samples else 0,
        }

    def show_summary(self, last_n: int = 10) -> None:
        """Display cost summary table."""
        summary = self.get_summary(last_n)

        console.print(Panel.fit(f"[bold cyan]Cost Summary ({self.provider.upper()})[/bold cyan]", border_style="cyan"))

        table = Table(show_header=True)
        table.add_column("Metric", style="cyan")
        table.add_column("Value", justify="right")

        table.add_row("Runs", str(summary["runs"]))
        table.add_row("Samples Processed", str(summary["samples"]))
        table.add_row("CPU Hours", f"{summary['cpu_hours']:.2f}")
        table.add_row("GPU Hours", f"{summary['gpu_hours']:.2f}")
        table.add_row("Estimated Cost", f"${summary['cost_usd']:.4f}")
        table.add_row("Avg Cost/Run", f"${summary['avg_cost_per_run']:.4f}")
        table.add_row("Avg Cost/Sample", f"${summary['avg_cost_per_sample']:.4f}")

        console.print(table)

        # Show recent runs
        history = self.load_history()[-5:]
        if history:
            console.print("\n[bold]Recent Runs:[/bold]")
            run_table = Table(show_header=True)
            run_table.add_column("Run ID", style="cyan")
            run_table.add_column("Preset")
            run_table.add_column("Samples")
            run_table.add_column("CPU h", justify="right")
            run_table.add_column("GPU h", justify="right")
            run_table.add_column("Cost", justify="right")
            run_table.add_column("Date")

            for r in history:
                run_table.add_row(
                    r["run_id"][:12],
                    r["preset"],
                    str(r["samples"]),
                    f"{r['total_cpu_hours']:.2f}",
                    f"{r['total_gpu_hours']:.2f}",
                    f"${r['estimated_cost_usd']:.4f}",
                    datetime.fromtimestamp(r["start_time"]).strftime("%Y-%m-%d %H:%M"),
                )
            console.print(run_table)


def estimate_run_cost(preset: str, samples: int, provider: str = "aws") -> dict:
    """Estimate cost for a preset run."""
    # Rough estimates per sample
    estimates = {
        "quick-rna": {"cpu_h": 0.5, "gpu_h": 0},
        "full-isoseq": {"cpu_h": 2.0, "gpu_h": 0},
        "drna-native": {"cpu_h": 1.5, "gpu_h": 0},
        "mod-discovery": {"cpu_h": 1.0, "gpu_h": 1.0},
        "clinical-fast": {"cpu_h": 0.3, "gpu_h": 0},
        "comprehensive": {"cpu_h": 4.0, "gpu_h": 1.0},
    }

    base = estimates.get(preset, {"cpu_h": 1.0, "gpu_h": 0})
    pricing = CLOUD_PRICING.get(provider, CLOUD_PRICING["local"])

    cpu_total = base["cpu_h"] * samples
    gpu_total = base["gpu_h"] * samples

    cost = cpu_total * pricing["cpu"] + gpu_total * pricing["gpu"]

    return {
        "preset": preset,
        "samples": samples,
        "provider": provider,
        "cpu_hours": cpu_total,
        "gpu_hours": gpu_total,
        "estimated_cost_usd": cost,
        "cost_per_sample": cost / samples if samples else 0,
    }


def show_cost_estimates() -> None:
    """Show cost estimates for all presets."""
    console.print(Panel.fit("[bold cyan]Cost Estimates (per sample)[/bold cyan]", border_style="cyan"))

    presets = ["quick-rna", "full-isoseq", "drna-native", "mod-discovery", "clinical-fast", "comprehensive"]
    providers = ["aws", "gcp", "azure", "local"]

    table = Table(show_header=True)
    table.add_column("Preset", style="cyan")
    for p in providers:
        table.add_column(p.upper(), justify="right")

    for preset in presets:
        row = [preset]
        for provider in providers:
            est = estimate_run_cost(preset, 1, provider)
            row.append(f"${est['estimated_cost_usd']:.4f}")
        table.add_row(*row)

    console.print(table)
    console.print("\n[dim]Note: Estimates based on typical runtimes. Actual costs vary by data size, cluster, and region.[/dim]")