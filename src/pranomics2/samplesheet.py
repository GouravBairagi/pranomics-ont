from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table

console = Console()


@dataclass
class SampleInfo:
    sample_id: str
    condition: str
    replicate: int = 1
    barcode: str = ""
    batch: str = ""
    fastq_path: str = ""
    notes: str = ""

    def to_row(self) -> list[str]:
        return [self.sample_id, self.condition, str(self.replicate),
                self.barcode, self.batch, self.fastq_path, self.notes]

    @classmethod
    def headers(cls) -> list[str]:
        return ["sample_id", "condition", "replicate", "barcode", "batch", "fastq_path", "notes"]


DEFAULT_SAMPLESHEET = Path.home() / "pranomics2_data" / "samplesheet.csv"


def create_samplesheet_wizard(path: Optional[Path] = None) -> Path:
    """Interactive wizard to create samplesheet."""
    path = path or DEFAULT_SAMPLESHEET
    path.parent.mkdir(parents=True, exist_ok=True)

    console.print(Panel.fit("[bold cyan]Samplesheet Wizard[/bold cyan]", border_style="cyan"))
    console.print("Create a samplesheet with sample metadata for differential expression analysis.\n")

    samples: list[SampleInfo] = []

    # Load existing if any
    if path.exists() and Confirm.ask(f"[yellow]Samplesheet exists at {path}. Load and edit?[/yellow]", default=True):
        samples = load_samplesheet(path)
        console.print(f"Loaded {len(samples)} existing samples.")
        if not Confirm.ask("Add more samples?", default=True):
            return path

    while True:
        console.print(f"\n[bold]Sample #{len(samples) + 1}[/bold]")

        sample_id = Prompt.ask("Sample ID (e.g., sample1, WT_rep1)", default=f"sample{len(samples) + 1}")
        if any(s.sample_id == sample_id for s in samples):
            console.print("[red]Sample ID already exists![/red]")
            continue

        condition = Prompt.ask("Condition (e.g., Control, Treated, Day0, Day7)", default="Control")
        replicate = IntPrompt.ask("Replicate number", default=1)
        barcode = Prompt.ask("Barcode (optional, e.g., barcode01)", default="")
        batch = Prompt.ask("Batch (optional, e.g., batch1, run2)", default="")
        fastq_path = Prompt.ask("FASTQ path (optional, relative to data/)", default=f"data/{sample_id}/")
        notes = Prompt.ask("Notes (optional)", default="")

        sample = SampleInfo(
            sample_id=sample_id,
            condition=condition,
            replicate=replicate,
            barcode=barcode,
            batch=batch,
            fastq_path=fastq_path,
            notes=notes
        )
        samples.append(sample)

        # Show summary
        table = Table(show_header=True)
        table.add_column("Field", style="cyan")
        table.add_column("Value")
        for h, v in zip(SampleInfo.headers(), sample.to_row()):
            table.add_row(h, v)
        console.print(table)

        if not Confirm.ask("\nAdd another sample?", default=True):
            break

    save_samplesheet(samples, path)
    console.print(f"\n[green]✓ Samplesheet saved: {path}[/green]")
    console.print(f"  {len(samples)} samples, {len(set(s.condition for s in samples))} conditions")

    return path


def load_samplesheet(path: Path) -> list[SampleInfo]:
    """Load samplesheet from CSV."""
    samples = []
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            samples.append(SampleInfo(
                sample_id=row.get("sample_id", ""),
                condition=row.get("condition", ""),
                replicate=int(row.get("replicate", 1)),
                barcode=row.get("barcode", ""),
                batch=row.get("batch", ""),
                fastq_path=row.get("fastq_path", ""),
                notes=row.get("notes", "")
            ))
    return samples


def save_samplesheet(samples: list[SampleInfo], path: Path) -> None:
    """Save samplesheet to CSV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(SampleInfo.headers())
        for s in samples:
            writer.writerow(s.to_row())


def validate_samplesheet(path: Path) -> tuple[bool, list[str]]:
    """Validate samplesheet for common issues."""
    errors = []
    warnings = []

    if not path.exists():
        errors.append(f"Samplesheet not found: {path}")
        return False, errors

    samples = load_samplesheet(path)

    if not samples:
        errors.append("No samples in samplesheet")
        return False, errors

    # Check duplicates
    ids = [s.sample_id for s in samples]
    if len(ids) != len(set(ids)):
        errors.append("Duplicate sample_ids found")

    # Check conditions
    conditions = set(s.condition for s in samples)
    if len(conditions) < 2:
        warnings.append("Only one condition found - DEG analysis needs at least 2 conditions")

    # Check replicates
    for cond in conditions:
        cond_samples = [s for s in samples if s.condition == cond]
        if len(cond_samples) < 2:
            warnings.append(f"Condition '{cond}' has only {len(cond_samples)} replicate(s) - recommend ≥2")

    # Check FASTQ paths exist (if provided)
    for s in samples:
        if s.fastq_path:
            fastq_dir = Path.home() / "pranomics2_data" / s.fastq_path
            if not fastq_dir.exists():
                warnings.append(f"FASTQ path not found for {s.sample_id}: {fastq_dir}")

    return len(errors) == 0, errors + warnings


def samplesheet_status(path: Optional[Path] = None) -> dict:
    """Get samplesheet status for display."""
    path = path or DEFAULT_SAMPLESHEET
    if not path.exists():
        return {"exists": False, "path": str(path)}

    samples = load_samplesheet(path)
    conditions = {}
    for s in samples:
        conditions.setdefault(s.condition, 0)
        conditions[s.condition] += 1

    return {
        "exists": True,
        "path": str(path),
        "n_samples": len(samples),
        "n_conditions": len(conditions),
        "conditions": conditions,
        "has_replicates": all(c >= 2 for c in conditions.values()),
    }


# Add Panel import at top if not present
from rich.panel import Panel