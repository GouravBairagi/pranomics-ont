from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table

from .config import PipelineConfig, StageConfig, default_config, load_config, save_config, CONFIG_PATH
from .presets import PresetPipeline, get_preset, list_presets, apply_preset, recommend_preset, get_preset_summary
from .registry import DEFAULT_STAGE_ORDER, get_stage_tools, list_available_tools
from .doctor import get_system_info


console = Console()


@dataclass
class WizardState:
    config: PipelineConfig
    step: int = 0
    total_steps: int = 8
    mode: str = "customize"  # "preset" or "customize"
    selected_preset: Optional[PresetPipeline] = None


def print_header(title: str, subtitle: str = "") -> None:
    console.print()
    console.print(Panel.fit(f"[bold cyan]{title}[/bold cyan]", subtitle=subtitle, border_style="cyan"))


def print_step_header(step: int, total: int, title: str) -> None:
    console.print(f"\n[bold]Step {step}/{total}:[/bold] {title}")
    console.print("─" * 60)


def print_recommendation(text: str) -> None:
    console.print(f"[green]💡 Recommended:[/green] {text}")


def print_info(text: str) -> None:
    console.print(f"[dim]ℹ️  {text}[/dim]")


def prompt_choice(question: str, choices: list[str], default: int = 1) -> int:
    """Prompt user to choose from numbered options."""
    console.print(f"\n[bold]{question}[/bold]")
    for i, choice in enumerate(choices, 1):
        marker = "▸" if i == default else " "
        console.print(f"  {marker} [{i}] {choice}")

    while True:
        try:
            resp = Prompt.ask("Choice", default=str(default), show_default=False)
            idx = int(resp) - 1
            if 0 <= idx < len(choices):
                return idx
            console.print("[red]Invalid choice. Try again.[/red]")
        except ValueError:
            console.print("[red]Please enter a number.[/red]")


def prompt_multichoice(question: str, choices: list[str], recommended: list[int] = None) -> list[int]:
    """Prompt user to select multiple options (comma-separated)."""
    recommended = recommended or []
    console.print(f"\n[bold]{question}[/bold]")
    for i, choice in enumerate(choices, 1):
        rec_marker = " ✅" if i in recommended else ""
        console.print(f"  [{i}] {choice}{rec_marker}")

    print_info("Enter comma-separated numbers (e.g., 1,3) or 'all'")
    while True:
        resp = Prompt.ask("Choices", default=",".join(str(i) for i in recommended) if recommended else "")
        if resp.lower() == "all":
            return list(range(1, len(choices) + 1))
        try:
            indices = [int(x.strip()) - 1 for x in resp.split(",")]
            if all(0 <= i < len(choices) for i in indices):
                return [i + 1 for i in indices]
            console.print("[red]Invalid choice(s). Try again.[/red]")
        except ValueError:
            console.print("[red]Please enter numbers separated by commas.[/red]")


def prompt_path(question: str, default: str = "", required: bool = False) -> Optional[Path]:
    """Prompt for a file/directory path."""
    while True:
        resp = Prompt.ask(f"{question} [default: {default}]" if default else question, default=default or "")
        if not resp and not required:
            return None
        if not resp and required:
            console.print("[red]This field is required.[/red]")
            continue
        path = Path(resp).expanduser()
        if path.exists() or not required:
            return path
        console.print(f"[yellow]Warning: {path} does not exist. Continue anyway?[/yellow]")
        if Confirm.ask("Continue?"):
            return path


def prompt_text(question: str, default: str = "", required: bool = False) -> str:
    """Prompt for free text input."""
    while True:
        resp = Prompt.ask(f"{question} [default: {default}]" if default else question, default=default)
        if resp or not required:
            return resp
        console.print("[red]This field is required.[/red]")


def step_chemistry(state: WizardState) -> None:
    """Step 1: Data chemistry."""
    print_step_header(1, 8, "Data Chemistry & Type")

    console.print("What type of ONT sequencing data do you have?")
    choices = [
        "cDNA (standard RNA-seq, most common)",
        "dRNA (direct RNA, native modifications)",
        "DNA (genomic DNA sequencing)",
        "Auto-detect from files",
    ]
    idx = prompt_choice("Select chemistry:", choices, default=1)

    chem_map = {0: "cDNA", 1: "dRNA", 2: "DNA", 3: "cDNA"}
    state.config.library_chemistry = chem_map[idx]

    if idx == 3:
        print_info("Will auto-detect from first FASTQ file in watch_dir")


def step_basecall(state: WizardState) -> None:
    """Step 2: Basecalling."""
    print_step_header(2, 8, "Basecalling")

    console.print("Are your files already basecalled (FASTQ/BAM), or do you need basecalling?")
    choices = [
        "✅ NONE - Already have FASTQ/BAM files (RECOMMENDED)",
        "🔄 DORADO - ONT official basecaller (requires NVIDIA GPU)",
        "📦 POD5 - Convert POD5 files to FASTQ",
    ]
    print_recommendation("Most users have pre-basecalled FASTQ from MinKNOW")
    idx = prompt_choice("Select basecalling:", choices, default=1)

    tools_map = {0: ["none"], 1: ["dorado"], 2: ["pod5"]}
    state.config.stages["basecall"] = StageConfig(enabled=True, tools=tools_map[idx])

    if idx == 1:
        sys_info = get_system_info()
        if not sys_info.gpu_info:
            print_info("⚠️  Dorado requires NVIDIA GPU. No GPU detected - will be slow on CPU")
        else:
            print_info(f"✅ GPU detected: {sys_info.gpu_info[0]['name']}")


def step_qc(state: WizardState) -> None:
    """Step 3: Quality Control."""
    print_step_header(3, 8, "Quality Control & Trimming")

    tools = get_stage_tools("qc")
    choices = []
    for name, spec in tools.items():
        choices.append(f"{name} - {spec.description}")

    recommended = [1, 2] if state.config.library_chemistry == "cDNA" else [1]
    if state.config.stages["basecall"].tools == ["dorado"]:
        recommended.append(2)  # pycoqc for dorado

    print_recommendation(f"NanoPlot (always) + PycoQC (if Dorado used)")
    selected = prompt_multichoice("Select QC tools (multi-select):", choices, recommended)

    selected_tools = [list(tools.keys())[i - 1] for i in selected]
    state.config.stages["qc"] = StageConfig(enabled=bool(selected_tools), tools=selected_tools)


def step_align(state: WizardState) -> None:
    """Step 4: Alignment."""
    print_step_header(4, 8, "Read Alignment")

    tools = get_stage_tools("align")
    choices = [f"{name} - {spec.description}" for name, spec in tools.items()]
    print_recommendation("Minimap2 + Samtools (splice-aware, fast, standard)")
    idx = prompt_choice("Select aligner:", choices, default=1)

    selected_tool = list(tools.keys())[idx]
    state.config.stages["align"] = StageConfig(enabled=True, tools=[selected_tool])


def step_quant(state: WizardState) -> None:
    """Step 5: Quantification."""
    print_step_header(5, 8, "Quantification Method")

    tools = get_stage_tools("quant")
    choices = [f"{name} - {spec.description}" for name, spec in tools.items()]

    print_recommendation("featureCounts (gene-level, robust) + bambu (if isoform discovery needed)")
    selected = prompt_multichoice("Select quantification (multi-select):", choices, recommended=[1, 3])

    selected_tools = [list(tools.keys())[i - 1] for i in selected]
    state.config.stages["quant"] = StageConfig(enabled=bool(selected_tools), tools=selected_tools)


def step_deg(state: WizardState) -> None:
    """Step 6: Differential Expression."""
    print_step_header(6, 8, "Differential Expression Statistics")

    tools = get_stage_tools("deg")
    choices = [f"{name} - {spec.description}" for name, spec in tools.items()]
    print_recommendation("DESeq2 + apeglm (gold standard, most publications)")
    idx = prompt_choice("Select DEG method:", choices, default=1)

    selected_tool = list(tools.keys())[idx]
    state.config.stages["deg"] = StageConfig(enabled=True, tools=[selected_tool])


def step_splice_enrich(state: WizardState) -> None:
    """Step 7: Splicing & Enrichment."""
    print_step_header(7, 8, "Splicing Analysis & Functional Enrichment")

    tools = get_stage_tools("splice_enrich")
    choices = [f"{name} - {spec.description}" for name, spec in tools.items()]
    print_recommendation("IsoformSwitchAnalyzeR + clusterProfiler (isoform switching + GO/KEGG)")
    selected = prompt_multichoice("Select analyses (multi-select):", choices, recommended=[1, 3])

    selected_tools = [list(tools.keys())[i - 1] for i in selected]
    state.config.stages["splice_enrich"] = StageConfig(enabled=bool(selected_tools), tools=selected_tools)


def step_mods(state: WizardState) -> None:
    """Step 8: Modifications."""
    print_step_header(8, 8, "Epitranscriptomics (Modifications)")

    tools = get_stage_tools("mods")
    choices = [f"{name} - {spec.description}" for name, spec in tools.items()]
    choices.append("None - Skip modification analysis")
    print_recommendation("modkit (broad modifications) + m6anet (m6A specific) if dRNA")
    selected = prompt_multichoice("Select tools (multi-select):", choices, recommended=[3])

    if len(selected) == 1 and selected[0] == len(choices):  # "None"
        state.config.stages["mods"] = StageConfig(enabled=False, tools=[])
    else:
        selected_tools = [list(tools.keys())[i - 1] for i in selected if i <= len(tools)]
        state.config.stages["mods"] = StageConfig(enabled=bool(selected_tools), tools=selected_tools)


def step_paths(state: WizardState) -> None:
    """Step 9: Paths & Samplesheet."""
    print_step_header(9, 9, "Paths & Samplesheet")

    state.config.watch_dir = prompt_path("Watch directory (where MinKNOW drops files)", str(state.config.watch_dir), required=True)
    state.config.output_dir = prompt_path("Output directory", str(state.config.output_dir), required=True)
    state.config.genome_fa = prompt_path("Reference genome FASTA", str(state.config.genome_fa) if state.config.genome_fa else "", required=True)
    state.config.annotation_gtf = prompt_path("Annotation GTF", str(state.config.annotation_gtf) if state.config.annotation_gtf else "", required=True)
    state.config.samplesheet = prompt_path("Samplesheet CSV (sample_id,condition,barcode)", str(state.config.samplesheet) if state.config.samplesheet else "", required=True)

    # Watch genes
    genes = prompt_text("Watch genes (comma-separated, e.g., TP53,EGFR,MYC)", ",".join(state.config.watch_genes))
    state.config.watch_genes = [g.strip() for g in genes.split(",") if g.strip()]

    # DEG threshold
    threshold = IntPrompt.ask("DEG checkpoint threshold (mapped reads)", default=state.config.deg_checkpoint_threshold)
    state.config.deg_checkpoint_threshold = threshold

    # Threads/memory
    state.config.threads = IntPrompt.ask("Threads", default=state.config.threads)
    state.config.memory_gb = IntPrompt.ask("Memory (GB)", default=state.config.memory_gb)


def run_wizard(config: Optional[PipelineConfig] = None) -> PipelineConfig:
    """Run the interactive setup wizard."""
    if config is None:
        config = default_config()

    state = WizardState(config=config)

    print_header("PRANOMICS-2 Setup Wizard", "Interactive pipeline configuration")

    # Step 0: Preset vs Customize
    console.print("\n[bold]How would you like to configure your pipeline?[/bold]")
    console.print("  [1] 🎯 Recommended Pipeline (choose a preset)")
    console.print("  [2] ⚙️  Customize Step-by-Step")
    print_recommendation("Start with a preset, then customize if needed")

    choice = prompt_choice("Select mode:", [
        "🎯 Recommended Pipeline (preset)",
        "⚙️  Customize Step-by-Step",
    ], default=1)

    if choice == 0:
        # Preset mode
        state.mode = "preset"
        print_header("Available Presets")
        presets = list_presets()
        for i, preset in enumerate(presets, 1):
            console.print(f"\n[bold]{i}. {preset.name}[/bold]")
            console.print(f"   {preset.description}")
            console.print(f"   Chemistry: {preset.chemistry} | Time: {preset.estimated_time} | GPU: {'Yes' if preset.gpu_required else 'No'}")

        idx = prompt_choice("Select preset:", [p.name for p in presets], default=1)
        state.selected_preset = presets[idx]
        apply_preset(state.config, state.selected_preset.id)

        # Ask if they want to customize
        if Confirm.ask("\nCustomize this preset further?", default=False):
            state.mode = "customize"
        else:
            # Skip to paths
            step_paths(state)
    else:
        state.mode = "customize"

    # Customize steps
    if state.mode == "customize":
        steps = [
            ("Chemistry", step_chemistry),
            ("Basecalling", step_basecall),
            ("Quality Control", step_qc),
            ("Alignment", step_align),
            ("Quantification", step_quant),
            ("Differential Expression", step_deg),
            ("Splicing & Enrichment", step_splice_enrich),
            ("Modifications", step_mods),
        ]

        for i, (name, func) in enumerate(steps, 1):
            state.step = i
            func(state)

        # Final paths step
        state.step = 9
        step_paths(state)

    # Summary
    print_header("Configuration Summary")
    console.print(f"Mode: {state.mode}")
    if state.selected_preset:
        console.print(f"Base preset: {state.selected_preset.name}")
    console.print(f"Chemistry: {state.config.library_chemistry}")
    for stage in DEFAULT_STAGE_ORDER:
        sc = state.config.stages.get(stage, StageConfig())
        tools = ", ".join(sc.tools) if sc.tools else "none"
        status = "✅" if sc.enabled else "⏭️"
        console.print(f"  {status} {stage}: {tools}")
    console.print(f"Watch dir: {state.config.watch_dir}")
    console.print(f"Output dir: {state.config.output_dir}")

    if Confirm.ask("\nSave this configuration?", default=True):
        save_config(state.config)
        console.print(f"[green]✅ Saved to {CONFIG_PATH}[/green]")

    return state.config


def run_setup_command() -> None:
    """Entry point for `pranomics2 setup` command."""
    try:
        config = load_config()
        run_wizard(config)
    except KeyboardInterrupt:
        console.print("\n[yellow]Setup cancelled.[/yellow]")
        sys.exit(1)
    except Exception as e:
        console.print(f"\n[red]Error: {e}[/red]")
        sys.exit(1)