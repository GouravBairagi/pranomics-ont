from __future__ import annotations

import gzip
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table
from rich.panel import Panel
from rich.columns import Columns
from rich.align import Align
from rich.text import Text
from rich import box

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
    preset_reason: str
    preset_description: str


PRESETS = {
    "quick-rna": {
        "name": "Quick RNA-seq (cDNA)",
        "description": "Standard gene-level differential expression. Fast, minimal dependencies.",
        "chemistry": "cDNA",
        "time": "30-60 min/sample",
        "gpu": False,
        "stages": ["QC", "Align", "Quantify", "DEG"],
        "tools": ["NanoPlot", "Minimap2", "featureCounts", "DESeq2"],
        "best_for": "Quick gene-level analysis, beginners, standard cDNA",
    },
    "full-isoseq": {
        "name": "Full Isoform Discovery (cDNA)",
        "description": "Complete isoform analysis: novel transcripts, switching, enrichment.",
        "chemistry": "cDNA",
        "time": "2-4 hours/sample",
        "gpu": False,
        "stages": ["QC", "Align", "Quantify (bambu)", "DEG", "IsoSwitch", "Enrichment"],
        "tools": ["NanoPlot", "Minimap2", "bambu", "DESeq2", "IsoformSwitchAnalyzeR", "clusterProfiler"],
        "best_for": "Novel isoform discovery, publication-ready analysis",
    },
    "drna-native": {
        "name": "Direct RNA-seq (dRNA)",
        "description": "Native RNA analysis: no cDNA synthesis bias, native modifications.",
        "chemistry": "dRNA",
        "time": "1-2 hours/sample",
        "gpu": False,
        "stages": ["QC", "Align", "Quantify (oarfish)", "DEG", "DEXSeq", "Enrichment"],
        "tools": ["NanoPlot", "Minimap2", "oarfish", "DESeq2", "DEXSeq", "clusterProfiler"],
        "best_for": "Direct RNA, native modifications, no amplification bias",
    },
    "mod-discovery": {
        "name": "Modification Discovery",
        "description": "Epitranscriptomics focus: modified bases, m6A, signal-level analysis.",
        "chemistry": "dRNA",
        "time": "2-3 hours/sample",
        "gpu": True,
        "stages": ["Basecall (Dorado)", "QC", "Align", "DEG", "Modifications (modkit/m6anet)"],
        "tools": ["Dorado", "NanoPlot", "Minimap2", "DESeq2", "modkit", "m6anet"],
        "best_for": "Modified base detection, m6A analysis, signal-level",
    },
    "clinical-fast": {
        "name": "Clinical Fast-track",
        "description": "Minimal viable pipeline for diagnostic/clinical use. Gene-level only.",
        "chemistry": "cDNA",
        "time": "20-40 min/sample",
        "gpu": False,
        "stages": ["QC", "Align", "Quantify", "DEG"],
        "tools": ["NanoPlot", "Minimap2", "featureCounts", "DESeq2"],
        "best_for": "Clinical diagnostics, minimal viable, fast turnaround",
    },
    "comprehensive": {
        "name": "Comprehensive (Everything)",
        "description": "All stages enabled with recommended tools. Maximum insight, maximum compute.",
        "chemistry": "cDNA",
        "time": "4-8 hours/sample",
        "gpu": True,
        "stages": ["All stages", "All tools"],
        "tools": ["All available tools"],
        "best_for": "Maximum insight, resource-intensive, publication-ready",
    },
    "custom": {
        "name": "Custom Pipeline",
        "description": "Build your own pipeline - select tools for each stage manually.",
        "chemistry": "cDNA",
        "time": "Variable",
        "gpu": False,
        "stages": [],
        "tools": [],
        "best_for": "Advanced users who want full control over tool selection",
    },
}


def detect_input(path: Path) -> "DetectedInput":
    """Auto-detect input data type and suggest pipeline preset with clear reasoning."""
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
            suggested_preset="quick-rna", warnings=warnings,
            preset_reason="Default fallback",
            preset_description="Default preset for unknown data"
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

    # Determine data type with clear reasoning
    if pod5_files:
        data_type = "pod5"
        chemistry = "dRNA"
        reason = "POD5 files detected -> raw signal data -> requires basecalling"
        warnings.append("POD5 detected - requires Dorado basecalling (GPU recommended)")
    elif fastq_files:
        data_type = "fastq"
        if any("barcode" in str(f).lower() for f in fastq_files):
            barcoded = True
            reason = "FASTQ files in barcode folders detected -> multiplexed samples"
        else:
            reason = "FASTQ files detected -> standard basecalled data"
        chemistry = "cDNA"  # Default assumption
    elif bam_files:
        data_type = "bam"
        chemistry = "cDNA"
        reason = "BAM files detected -> already aligned, skip to quantification"
    else:
        data_type = "unknown"
        reason = "No recognized sequencing files found"
        warnings.append("No recognized sequencing files found")

    # Count samples
    if barcoded:
        barcode_dirs = set()
        for f in fastq_files:
            parts = f.relative_to(path).parts
            for part in parts:
                if "barcode" in part.lower():
                    barcode_dirs.add(part)
                    break
        sample_count = len(barcode_dirs) if barcode_dirs else len(fastq_files)
    else:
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

    # Suggest preset with clear reasoning
    suggested_preset, preset_reason, preset_description = suggest_preset_with_reason(
        data_type, chemistry, barcoded, sample_count, total_size_gb, has_references, reason
    )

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
        warnings=warnings,
        preset_reason=preset_reason,
        preset_description=preset_description,
    )


def suggest_preset_with_reason(
    data_type: str, chemistry: str, barcoded: bool,
    sample_count: int, size_gb: float, has_refs: bool, detection_reason: str
) -> tuple[str, str, str]:
    """Suggest preset with clear reasoning."""

    if data_type == "pod5":
        return ("mod-discovery",
                "POD5 raw signal detected -> needs basecalling + modification analysis",
                "Modification discovery with Dorado basecalling")
    elif data_type == "fastq":
        if chemistry == "dRNA":
            return ("drna-native",
                    "Direct RNA chemistry detected -> native RNA analysis pipeline",
                    "Native RNA analysis with modification detection")
        elif sample_count > 20 or size_gb > 50:
            return ("full-isoseq",
                    f"Large dataset ({sample_count} samples, {size_gb:.1f}GB) -> comprehensive isoform analysis",
                    "Full isoform discovery with novel transcript detection")
        else:
            return ("quick-rna",
                    f"Standard cDNA data ({sample_count} samples, {size_gb:.1f}GB) -> fast gene-level DE",
                    "Fast gene-level differential expression")
    elif data_type == "bam":
        return ("quick-rna",
                "Pre-aligned BAM files -> skip alignment, go straight to quantification",
                "Fast gene-level DE from aligned data")
    else:
        return ("quick-rna",
                "Unknown data type -> safe default",
                "Default gene-level DE")


def display_detection(detected: "DetectedInput") -> None:
    """Display detection results with professional UI."""

    console.print()
    console.print(Panel.fit(
        Align.center(Text("PRANOMICS-2 Auto-Detection", style="bold cyan")),
        border_style="bright_blue",
        padding=(1, 2),
        box=box.SQUARE
    ))

    console.print(Panel(
        f"[bold]Scanning:[/bold] {detected.path}",
        border_style="dim",
        padding=(0, 1),
        box=box.SQUARE
    ))

    # Detection summary table
    table = Table(show_header=True, header_style="bold", box=None)
    table.add_column("Property", style="cyan", width=20)
    table.add_column("Value")

    table.add_row("Data Type", detected.data_type.upper())
    table.add_row("Chemistry", detected.chemistry)
    table.add_row("Barcoded", "Yes" if detected.barcoded else "No")
    table.add_row("Samples Detected", str(detected.sample_count))
    table.add_row("Files Found", str(detected.file_count))
    table.add_row("Total Size", f"{detected.total_size_gb:.2f} GB")
    table.add_row("Samplesheet", "Found" if detected.has_samplesheet else "Missing")
    table.add_row("References", "Found" if detected.has_references else "Missing")

    console.print()
    console.print(Panel(
        table,
        title="[bold]Detection Summary",
        border_style="green",
        padding=(1, 2),
        box=box.SQUARE
    ))

    # Preset recommendation
    preset_info = PRESETS[detected.suggested_preset]
    gpu_str = "GPU Required" if preset_info['gpu'] else "CPU Only"
    tools_str = ", ".join(preset_info['tools'][:4]) + ("..." if len(preset_info['tools']) > 4 else "")

    console.print()
    console.print(Panel(
        f"[bold]Recommended Pipeline:[/bold] {preset_info['name']}\n\n"
        f"[bold]Description:[/bold] {preset_info['description']}\n\n"
        f"[bold]Reason:[/bold] {detected.preset_reason}\n\n"
        f"[bold]Stages:[/bold] {' -> '.join(preset_info['stages'])}\n"
        f"[bold]Tools:[/bold] {tools_str}\n"
        f"[bold]Time:[/bold] ~{preset_info['time']} per sample\n"
        f"[bold]Hardware:[/bold] {gpu_str}",
        title="[bold]Recommended Pipeline",
        border_style="bright_magenta",
        padding=(1, 2),
        box=box.SQUARE
    ))

    # Warnings
    if detected.warnings:
        console.print()
        console.print(Panel(
            "\n".join(f"WARNING: {w}" for w in detected.warnings),
            title="[bold yellow]Warnings",
            border_style="yellow",
            padding=(1, 2),
            box=box.SQUARE
        ))


def get_tool_recommendation(stage: str, data_type: str, chemistry: str) -> str:
    """Get recommended tool for a stage based on data type and chemistry."""
    recommendations = {
        "basecall": {
            "pod5": "dorado (required for POD5)",
            "fastq": "none (already basecalled)",
            "bam": "none (already aligned)",
        },
        "qc": {
            "pod5": "pycoqc (for basecalling QC)",
            "fastq": "nanoplot (general QC)",
        },
        "align": {
            "pod5": "minimap2",
            "fastq": "minimap2",
            "bam": "skip (already aligned)",
        },
        "quant": {
            "pod5": "bambu (needs basecalling first)",
            "fastq": "featurecounts (gene) or bambu (isoform)",
            "bam": "featurecounts (gene) or bambu (isoform)",
        },
        "deg": {
            "default": "deseq2 (most robust)",
        },
        "splice_enrich": {
            "default": "iswitch (isoform switching)",
        },
        "mods": {
            "pod5": "modkit (requires POD5)",
            "dRNA": "modkit or m6anet",
        },
    }

    stage_recs = recommendations.get(stage, {})
    if chemistry in stage_recs:
        return stage_recs[chemistry]
    if data_type in stage_recs:
        return stage_recs[data_type]
    return stage_recs.get("default", "See options below")


def select_tools_per_stage(detected: "DetectedInput", preset: str) -> dict:
    """Allow user to select tools for each pipeline stage."""
    from .registry import get_all_tools, DEFAULT_STAGE_ORDER

    all_tools = get_all_tools()
    preset_info = PRESETS[preset]

    console.print()
    console.print(Panel(
        f"[bold]STEP 2 of 5:[/bold] Select Tools Per Stage\n\n"
        f"Customize tools for each pipeline stage. Press Enter for recommended tool.\n"
        f"[dim]Stages before BAM can be skipped if input is already BAM.[/dim]",
        title="STEP 2: Tool Selection Per Stage",
        border_style="cyan",
        padding=(1, 2),
        box=box.SQUARE
    ))

    tools_config = {}
    all_tools = get_all_tools()

    for stage in DEFAULT_STAGE_ORDER:
        stage_tools = all_tools.get(stage, {})
        if not stage_tools:
            continue

        # Check if this stage is enabled in the preset
        stage_enabled = stage in preset_info.get('stages', []) or stage in ['basecall', 'qc', 'align', 'quant', 'deg', 'splice_enrich', 'mods']
        if not stage_enabled:
            continue

        # Get recommendation
        recommendation = get_tool_recommendation(stage, detected.data_type, detected.chemistry)

        console.print()
        console.print(Panel(
            f"[bold]Stage: {stage.upper()}[/bold]\n"
            f"[dim]Recommended: {recommendation}[/dim]\n"
            f"Select tool for {stage}:",
            title=f"STAGE: {stage.upper()}",
            border_style="yellow",
            padding=(1, 2),
            box=box.SQUARE
        ))

        # List available tools with recommendations
        tool_items = list(stage_tools.items())

        # Add skip option for stages before alignment if input is BAM
        tool_items_with_skip = list(stage_tools.items())
        if stage in ["basecall", "qc"] and detected.data_type == "bam":
            tool_items_with_skip.insert(0, ("skip", type('obj', (object,), {
                'name': 'skip', 'description': 'Skip this stage (input already BAM)'
            })()))

        console.print(f"\n[bold]Available tools for {stage}:[/bold]")
        for i, (key, spec) in enumerate(tool_items_with_skip, 1):
            rec_marker = ""
            if key == "skip" and stage in ["basecall", "qc"] and detected.data_type == "bam":
                rec_marker = " [RECOMMENDED - input is BAM]"
            elif key in preset_info.get('tools', []):
                rec_marker = " [RECOMMENDED]"
            console.print(f"  [{i}] {spec.name}{rec_marker} - {spec.description}")

        console.print()

        # Default to skip if input is BAM and stage is before alignment
        default_choice = 1
        if stage in ["basecall", "qc"] and detected.data_type == "bam":
            default_choice = 1  # skip is first option

        choice = IntPrompt.ask(
            f"Select tool for {stage} (1-{len(tool_items_with_skip)})",
            choices=[str(i) for i in range(1, len(tool_items_with_skip) + 1)],
            default=default_choice,
            show_choices=False
        )

        selected_tool = tool_items_with_skip[choice - 1][0]
        tools_config[stage] = selected_tool
        console.print(f"  Selected: {selected_tool}\n")

    return tools_config


def select_custom_stages(detected: "DetectedInput", config: dict) -> dict:
    """Allow user to select which stages to enable in custom pipeline."""
    from .registry import DEFAULT_STAGE_ORDER, get_all_tools

    console.print()
    console.print(Panel(
        f"[bold]STEP 2 of 5:[/bold] Select Pipeline Stages\n\n"
        f"Choose which stages to include in your custom pipeline.\n"
        f"[dim]Stages before BAM can be skipped if input is already BAM.[/dim]",
        title="STEP 2: Select Pipeline Stages",
        border_style="cyan",
        padding=(1, 2),
        box=box.SQUARE
    ))

    all_tools = get_all_tools()
    stages_config = {}
    tools_config = {}

    for stage in DEFAULT_STAGE_ORDER:
        stage_tools = all_tools.get(stage, {})
        if not stage_tools:
            continue

        # Show stage info with recommendation
        recommendation = get_tool_recommendation(stage, detected.data_type, detected.chemistry)

        console.print()
        console.print(Panel(
            f"[bold]Stage: {stage.upper()}[/bold]\n"
            f"[dim]Recommended: {recommendation}[/dim]\n"
            f"Include this stage in your pipeline?",
            title=f"STAGE: {stage.upper()}",
            border_style="yellow",
            padding=(1, 2),
            box=box.SQUARE
        ))

        # List available tools with recommendations
        tool_items = list(all_tools.get(stage, {}).items())

        # Add skip option for stages before alignment if input is BAM
        tool_items_with_skip = list(stage_tools.items())
        if stage in ["basecall", "qc"] and detected.data_type == "bam":
            tool_items_with_skip.insert(0, ("skip", type('obj', (object,), {
                'name': 'skip', 'description': 'Skip this stage (input already BAM)'
            })()))

        console.print(f"\n[bold]Available tools for {stage}:[/bold]")
        for i, (key, spec) in enumerate(tool_items_with_skip, 1):
            rec_marker = " [RECOMMENDED]" if key == "skip" and stage in ["basecall", "qc"] and detected.data_type == "bam" else ""
            console.print(f"  [{i}] {spec.name}{rec_marker} - {spec.description}")

        console.print()

        # Default to skip if input is BAM and stage is before alignment
        default_include = True
        if stage in ["basecall", "qc"] and detected.data_type == "bam":
            default_include = False

        include = Confirm.ask(f"Include {stage} stage?", default=default_include)

        if include:
            stages_config[stage] = True

            console.print()
            console.print(Panel(
                f"[bold]Select tool for {stage}:[/bold]",
                title=f"SELECT TOOL: {stage.upper()}",
                border_style="yellow",
                padding=(1, 2),
                box=box.SQUARE
            ))
            for i, (key, spec) in enumerate(tool_items_with_skip, 1):
                rec_marker = " [RECOMMENDED]" if (key == "skip" and stage in ["basecall", "qc"] and detected.data_type == "bam") or \
                                   (stage == "align" and key == "minimap2") or \
                                   (stage == "qc" and key == "nanoplot") or \
                                   (stage == "quant" and key == "featurecounts") or \
                                   (stage == "deg" and key == "deseq2") or \
                                   (stage == "splice_enrich" and key == "iswitch") or \
                                   (stage == "mods" and key == "modkit") else ""
                console.print(f"  [{i}] {spec.name}{rec_marker} - {spec.description}")

            console.print()
            choice = IntPrompt.ask(
                f"Select tool for {stage} (1-{len(tool_items_with_skip)})",
                choices=[str(i) for i in range(1, len(tool_items_with_skip) + 1)],
                default=1,
                show_choices=False
            )

            selected_tool = tool_items_with_skip[choice - 1][0]
            tools_config[stage] = selected_tool
            console.print(f"  Selected: {selected_tool}\n")
        else:
            stages_config[stage] = False
            tools_config[stage] = None

    config["enabled_stages"] = stages_config
    config["tools"] = tools_config
    return config


def interactive_setup_from_detection(detected: "DetectedInput") -> dict:
    """Step-by-step interactive setup with numbered options."""

    console.print()
    console.print(Panel(
        Align.center(Text("PIPELINE CONFIGURATION", style="bold white on blue")),
        border_style="blue",
        padding=(1, 4),
        box=box.SQUARE
    ))

    config = {
        "preset": detected.suggested_preset,
        "data_type": detected.data_type,
        "chemistry": detected.chemistry,
        "barcoded": detected.barcoded,
    }

    # STEP 1: Pipeline Preset (includes Custom Pipeline with per-stage tools)
    console.print()
    console.print(Panel(
        f"[bold]STEP 1 of 4:[/bold] Select Analysis Pipeline\n\n"
        f"Recommended: [bold]{PRESETS[detected.suggested_preset]['name']}[/bold]\n"
        f"{PRESETS[detected.suggested_preset]['description']}\n\n"
        f"[dim]Reason: {detected.preset_reason}[/dim]",
        title="STEP 1: Select Pipeline",
        border_style="cyan",
        padding=(1, 2),
        box=box.SQUARE
    ))

    console.print("\n[bold]Available Pipelines:[/bold]\n")
    for i, (key, info) in enumerate(PRESETS.items(), 1):
        marker = ">>" if key == detected.suggested_preset else "  "
        gpu = " [GPU]" if info['gpu'] else " [CPU]"
        time_str = f" {info['time']}"
        best = f" - {info['best_for']}"
        marker_str = ">> " if key == detected.suggested_preset else "   "
        console.print(f"  [{i}] {marker_str}{info['name']}{gpu} {time_str} - {info['best_for']}")

    console.print()
    choice = IntPrompt.ask(
        "Enter number (1-7)",
        choices=[str(i) for i in range(1, 8)],
        default=1,
        show_choices=False
    )

    preset_keys = list(PRESETS.keys())
    config["preset"] = preset_keys[choice - 1]
    console.print(f"  Selected: {PRESETS[config['preset']]['name']}\n")

    # Handle custom pipeline - if custom selected, do per-stage tool selection
    if config["preset"] == "custom":
        config["tools"] = select_tools_per_stage(detected, "custom")
        # For custom, let user also choose which stages to enable
        config = select_custom_stages(detected, config)
    else:
        # For presets, use their predefined tools (no separate step needed)
        pass

    # STEP 2: Library Chemistry
    console.print()
    console.print(Panel(
        f"[bold]STEP 2 of 4:[/bold] Library Chemistry\n\n"
        f"Detected: [bold]{detected.chemistry}[/bold]\n"
        f"[dim]{detected.preset_reason}[/dim]\n\n"
        f"Select library chemistry:",
        title="STEP 2: Library Chemistry",
        border_style="cyan",
        padding=(1, 2),
        box=box.SQUARE
    ))

    console.print("\nOptions:")
    console.print("  [1] cDNA  - Standard RNA-seq (most common)")
    console.print("  [2] dRNA  - Direct RNA (native, no cDNA synthesis)")
    console.print("  [3] DNA   - Genomic DNA sequencing")
    console.print()

    chem_map = {"1": "cDNA", "2": "dRNA", "3": "DNA"}
    chem_default = "1" if detected.chemistry == "cDNA" else ("2" if detected.chemistry == "dRNA" else "3")
    chem_choice = Prompt.ask(
        "Enter number (1/2/3)",
        choices=["1", "2", "3"],
        default=chem_default,
        show_choices=False
    )
    config["chemistry"] = chem_map[chem_choice]
    console.print(f"  Selected: {config['chemistry']}\n")

    # STEP 3: Barcoding
    console.print()
    console.print(Panel(
        f"[bold]STEP 3 of 4:[/bold] Sample Multiplexing (Barcoding)\n\n"
        f"Detected: [bold]{'Barcoded (multiplexed)' if detected.barcoded else 'Not barcoded (single samples)'}[/bold]\n"
        f"[dim]{'Barcode folders detected' if detected.barcoded else 'No barcode folders found'}[/dim]\n\n"
        f"Is your data barcoded (multiplexed with ONT barcodes)?",
        title="STEP 3: Barcoding",
        border_style="cyan",
        padding=(1, 2),
        box=box.SQUARE
    ))

    console.print("\nOptions:")
    console.print("  [1] Yes - Samples multiplexed with ONT barcodes (barcode01, barcode02, etc.)")
    console.print("  [2] No  - Each sample in separate file/folder without barcodes")
    console.print()

    default_barcode = "1" if detected.barcoded else "2"
    barcode_choice = Prompt.ask(
        "Enter number (1/2)",
        choices=["1", "2"],
        default=default_barcode,
        show_choices=False
    )
    config["barcoded"] = barcode_choice == "1"
    console.print(f"  Selected: {'Barcoded' if config['barcoded'] else 'Not barcoded'}\n")

    # STEP 4: References & Samplesheet
    console.print()
    console.print(Panel(
        f"[bold]STEP 4 of 4:[/bold] References & Samplesheet\n\n"
        f"Current status:\n"
        f"  Samplesheet: {'Found' if detected.has_samplesheet else 'Missing'}\n"
        f"  Genome:      {'Found' if detected.has_references else 'Missing'}\n"
        f"  Annotation:  {'Found' if detected.annotation_path else 'Missing'}\n\n"
        f"Select action:",
        title="STEP 4: References & Samplesheet",
        border_style="cyan",
        padding=(1, 2),
        box=box.SQUARE
    ))

    console.print("\nOptions:")
    console.print("  [1] Continue anyway (add references/samplesheet later)")
    console.print("  [2] Download reference genomes now (human, mouse, E. coli, etc.)")
    console.print("  [3] Create samplesheet now (interactive wizard)")
    console.print("  [4] Go back and fix paths first")
    console.print()

    ref_choice = IntPrompt.ask(
        "Enter number (1-4)",
        choices=["1", "2", "3", "4"],
        default="1",
        show_choices=False
    )

    if ref_choice == 2:
        from .ref_manager import show_references, download_reference, load_ref_index
        show_references()
        ref_name = Prompt.ask("Enter reference name (e.g., hg38, ecoli, pf3d7)")
        if ref_name and download_reference(ref_name):
            index = load_ref_index()
            if ref_name in index:
                ref = index[ref_name]
                ref_dir = detected.path / "ref" / ref_name if (detected.path / "ref" / ref_name).exists() else Path.home() / "pranomics2_data" / "ref" / ref_name
                config["genome_fa"] = str(ref_dir / ref.genome_path)
                config["annotation_gtf"] = str(ref_dir / ref.annotation_path)
                console.print(f"[green]Config updated with {ref_name} paths[/green]")
    elif ref_choice == 3:
        from .samplesheet import create_samplesheet_wizard
        create_samplesheet_wizard()
    elif ref_choice == 4:
        console.print("[yellow]Please add reference files to ~/pranomics2_data/ref/ and samplesheet to ~/pranomics2_data/samplesheet.csv, then re-run.[/yellow]")
        return interactive_setup_from_detection(detected)

    # SUMMARY
    console.print()
    summary_lines = [
        f"  Pipeline:     {PRESETS[config['preset']]['name']}",
        f"  Chemistry:    {config['chemistry']}",
        f"  Barcoded:     {'Yes' if config['barcoded'] else 'No'}",
        f"  Watch dir:    {detected.path}",
    ]

    # Show custom tools if custom pipeline
    if config["preset"] == "custom" and "tools" in config:
        console.print()
        console.print("[bold]Custom Pipeline Stages & Tools:[/bold]")
        for stage, tool in config["tools"].items():
            if tool:
                console.print(f"  {stage.upper()}: {tool}")
            else:
                console.print(f"  {stage.upper()}: [dim]Disabled[/dim]")

    console.print()
    console.print(Panel(
        f"[bold]CONFIGURATION SUMMARY[/bold]\n\n" + "\n".join(summary_lines) + "\n\n"
        f"Proceed with environment setup and analysis?",
        title="CONFIGURATION SUMMARY",
        border_style="green",
        padding=(1, 2),
        box=box.SQUARE
    ))

    if Confirm.ask("Build environments and start analysis?", default=True):
        config["auto_run"] = True
    else:
        config["auto_run"] = False

    return config