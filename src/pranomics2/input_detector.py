from __future__ import annotations

import gzip
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.panel import Panel

console = Console()


@dataclass
class DetectedInput:
    path: Path
    data_type: str  # fastq, pod5, bam, unknown
    chemistry: str  # cDNA, dRNA, DNA, unknown
    barcoded: bool
    sample_count: int
    file_count: int
    total_size_gb: float
    has_samplesheet: bool
    samplesheet_path: Optional[Path]
    has_references: bool
    genome_path: Optional[Path]
    annotation_path: Optional[Path]
    suggested_preset: str
    warnings: list[str]


def detect_input(path: Path) -> DetectedInput:
    """Auto-detect input data type and suggest pipeline preset."""
    path = Path(path).expanduser().resolve()

    warnings = []
    data_type = "unknown"
    chemistry = "unknown"
    barcoded = False
    sample_count = 0
    file_count = 0
    total_size = 0
    has_samplesheet = False
    samplesheet_path = None
    has_references = False
    genome_path = None
    annotation_path = None

    if not path.exists():
        warnings.append(f"Path does not exist: {path}")
        return DetectedInput(
            path=path, data_type="unknown", chemistry="unknown",
            barcoded=False, sample_count=0, file_count=0,
            total_size_gb=0, has_samplesheet=False, samplesheet_path=None,
            has_references=False, genome_path=None, annotation_path=None,
            suggested_preset="quick-rna", warnings=warnings
        )

    # Scan for files
    fastq_files = list(path.rglob("*.fastq*")) + list(path.rglob("*.fq*"))
    pod5_files = list(path.rglob("*.pod5*"))
    bam_files = list(path.rglob("*.bam"))
    samplesheet_files = list(path.rglob("*samplesheet*")) + list(path.rglob("*sample_sheet*"))
    genome_files = list(path.rglob("*.fa*")) + list(path.rglob("*.fasta*"))
    annotation_files = list(path.rglob("*.gtf*")) + list(path.rglob("*.gff*"))

    file_count = len(fastq_files) + len(pod5_files) + len(bam_files)

    # Calculate total size
    for f in fastq_files + pod5_files + bam_files:
        try:
            total_size += f.stat().st_size
        except OSError:
            pass
    total_size_gb = total_size / (1024**3)

    # Determine data type
    if pod5_files:
        data_type = "pod5"
        chemistry = "dRNA"  # POD5 usually direct RNA
        warnings.append("POD5 detected - requires Dorado basecalling (GPU recommended)")
    elif fastq_files:
        data_type = "fastq"
        # Try to infer chemistry from file structure
        if any("barcode" in str(f).lower() for f in fastq_files):
            barcoded = True
        chemistry = "cDNA"  # Default assumption
    elif bam_files:
        data_type = "bam"
        chemistry = "cDNA"  # Already aligned
    else:
        data_type = "unknown"
        warnings.append("No recognized sequencing files found")

    # Count samples
    if barcoded:
        # Count unique barcode folders
        barcode_dirs = set()
        for f in fastq_files:
            parts = f.relative_to(path).parts
            for i, part in enumerate(parts):
                if "barcode" in part.lower():
                    barcode_dirs.add(part)
                    break
        sample_count = len(barcode_dirs) if barcode_dirs else len(fastq_files)
    else:
        # Each FASTQ file could be a sample
        sample_count = len(fastq_files) if fastq_files else (len(bam_files) if bam_files else 1)

    # Check samplesheet
    if samplesheet_files:
        has_samplesheet = True
        samplesheet_path = samplesheet_files[0]

    # Check references
    if genome_files:
        has_references = True
        genome_path = genome_files[0]
    if annotation_files:
        annotation_path = annotation_files[0]

    # Suggest preset
    suggested_preset = suggest_preset(data_type, chemistry, barcoded, sample_count, total_size_gb, has_references)

    return DetectedInput(
        path=path,
        data_type=data_type,
        chemistry=chemistry,
        barcoded=barcoded,
        sample_count=sample_count,
        file_count=file_count,
        total_size_gb=round(total_size_gb, 2),
        has_samplesheet=has_samplesheet,
        samplesheet_path=samplesheet_path,
        has_references=has_references,
        genome_path=genome_path,
        annotation_path=annotation_path,
        suggested_preset=suggested_preset,
        warnings=warnings
    )


def suggest_preset(data_type: str, chemistry: str, barcoded: bool,
                   sample_count: int, size_gb: float, has_refs: bool) -> str:
    """Suggest best preset based on detected input."""
    if data_type == "pod5":
        return "mod-discovery" if chemistry == "dRNA" else "drna-native"
    elif data_type == "fastq":
        if chemistry == "dRNA":
            return "drna-native"
        elif sample_count > 20 or size_gb > 50:
            return "full-isoseq"
        else:
            return "quick-rna"
    elif data_type == "bam":
        return "quick-rna"  # Already aligned, just quantify
    else:
        return "quick-rna"


def display_detection(detected: DetectedInput) -> None:
    """Display detection results in a nice table."""
    console.print(Panel.fit(
        f"[bold cyan]Auto-Detection Results[/bold cyan]\n"
        f"Path: {detected.path}",
        border_style="cyan"
    ))

    table = Table(show_header=True, header_style="bold")
    table.add_column("Property", style="cyan")
    table.add_column("Value")

    table.add_row("Data Type", detected.data_type.upper())
    table.add_row("Chemistry", detected.chemistry)
    table.add_row("Barcoded", "Yes" if detected.barcoded else "No")
    table.add_row("Samples Detected", str(detected.sample_count))
    table.add_row("Files Found", str(detected.file_count))
    table.add_row("Total Size", f"{detected.total_size_gb:.2f} GB")
    table.add_row("Samplesheet", "✓ Found" if detected.has_samplesheet else "✗ Missing")
    table.add_row("References", "✓ Found" if detected.has_references else "✗ Missing")
    table.add_row("Suggested Preset", f"[bold green]{detected.suggested_preset}[/bold green]")

    console.print(table)

    if detected.warnings:
        console.print("\n[bold yellow]Warnings:[/bold yellow]")
        for w in detected.warnings:
            console.print(f"  ⚠ {w}")


def interactive_setup_from_detection(detected: DetectedInput) -> dict:
    """Interactive setup based on detection results."""
    console.print(f"\n[bold]Suggested preset: {detected.suggested_preset}[/bold]")

    config = {
        "preset": detected.suggested_preset,
        "data_type": detected.data_type,
        "chemistry": detected.chemistry,
        "barcoded": detected.barcoded,
    }

    # Confirm or change preset
    if not Confirm.ask(f"Use suggested preset '{detected.suggested_preset}'?", default=True):
        console.print("\nAvailable presets:")
        presets = [
            ("1", "quick-rna", "Gene-level DE, fast"),
            ("2", "full-isoseq", "Isoform discovery, comprehensive"),
            ("3", "drna-native", "Direct RNA analysis"),
            ("4", "mod-discovery", "Modification detection"),
            ("5", "clinical-fast", "Minimal clinical"),
            ("6", "comprehensive", "All stages"),
        ]
        for k, name, desc in presets:
            console.print(f"  [{k}] {name} - {desc}")
        choice = Prompt.ask("Select preset", choices=[str(i) for i in range(1, 7)], default="1")
        preset_map = {
            "1": "quick-rna", "2": "full-isoseq", "3": "drna-native",
            "4": "mod-discovery", "5": "clinical-fast", "6": "comprehensive"
        }
        config["preset"] = preset_map[choice]

    # Chemistry override
    if detected.chemistry != "unknown":
        chem = Prompt.ask("Library chemistry", choices=["cDNA", "dRNA", "DNA"], default=detected.chemistry)
        config["chemistry"] = chem

    # Barcoding override
    if detected.barcoded:
        config["barcoded"] = Confirm.ask("Data is barcoded?", default=True)
    else:
        config["barcoded"] = Confirm.ask("Data is barcoded?", default=False)

    return config