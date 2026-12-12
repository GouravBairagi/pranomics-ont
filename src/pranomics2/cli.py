from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table
from rich.align import Align
from rich.text import Text
from rich import box

from . import __version__
from .config import PipelineConfig, StageConfig, ContrastConfig, default_config, load_config, save_config, DEFAULT_BASE_DIR, DEFAULT_DATA_DIR, DEFAULT_OUTPUT_DIR, DEFAULT_REF_DIR
from .presets import list_presets, apply_preset, get_preset, recommend_preset
from .doctor import run_doctor, get_system_info
from .env_manager import build_all_envs, list_envs
from .report import generate_report
from .tui import run_tui
from .wizard import run_wizard
from .samplesheet import create_samplesheet_wizard, load_samplesheet, samplesheet_status, validate_samplesheet, DEFAULT_SAMPLESHEET
from .ref_manager import list_references, download_reference, add_custom_reference, remove_reference, ref_status, show_references
from .cloud_submit import submit_workflow, interactive_submit_config, SubmitConfig, submit_job, create_submit_scripts
from .docker_export import interactive_docker_config, export_all_formats, build_docker_image, build_singularity_image, DockerConfig
from .cost_tracker import CostTracker, estimate_run_cost, show_cost_estimates, DEFAULT_PROVIDER
from .input_detector import detect_input, display_detection, interactive_setup_from_detection, DetectedInput
from .sra_downloader import download_sra, interactive_sra_download, show_recommended_datasets, list_recent_ont_rna

app = typer.Typer(
    name="pranomics2",
    help="ONT RNA-seq analysis pipeline",
    add_completion=False,
    rich_markup_mode="rich",
    no_args_is_help=False,
    invoke_without_command=True,
)
console = Console()

# Standard folder structure (re-exported from config for backward compatibility)
CONFIG_FILE = DEFAULT_BASE_DIR / "config.yaml"


def ensure_dirs() -> None:
    """Create standard directory structure."""
    DEFAULT_DATA_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_REF_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def print_banner() -> None:
    console.print(Panel.fit(
        "[bold cyan]PRANOMICS-2[/bold cyan] - ONT RNA-seq Analysis Pipeline\n"
        "[dim]Simple · Automated · Reproducible[/dim]",
        border_style="cyan",
        box=box.SQUARE
    ))


def print_manual() -> None:
    print_banner()
    console.print("\n[bold]QUICK START[/bold]")
    console.print("""
1. [cyan]pranomics2 init[/cyan]     - Set up folders & download reference genomes
2. [cyan]pranomics2 check[/cyan]    - Run system checks (dependencies, GPU, disk, references)
3. [cyan]pranomics2 run[/cyan]      - Run pipeline (auto-detects data or shows menu)
4. [cyan]pranomics2 report[/cyan]   - Generate HTML report after analysis
""")
    console.print("[bold]FOLDER STRUCTURE[/bold]")
    console.print(f"""
{DEFAULT_BASE_DIR}/
├── data/           ← Put your FASTQ files here (auto-detected)
│   ├── sample1/
│   │   └── reads.fastq.gz
│   └── sample2/
│       └── reads.fastq.gz
├── ref/            ← Reference genomes (auto-downloaded or add yours)
│   ├── genome.fa
│   └── annotation.gtf
├── output/         ← Results appear here
└── config.yaml     ← Your settings (auto-managed)
""")

    console.print("[bold]COMMANDS[/bold]")
    cmds = [
        ("pranomics2 init", "Set up folders & download reference genomes"),
        ("pranomics2 check", "Run system checks (dependencies, GPU, disk, refs)"),
        ("pranomics2 run", "Run pipeline (auto-detects data or shows menu)"),
        ("pranomics2 report", "Generate interactive HTML report"),
        ("pranomics2 status", "Check pipeline status"),
        ("pranomics2 clean", "Clean temporary files"),
    ]
    for cmd, desc in [
        ("pranomics2 init", "Set up folders & download reference genomes"),
        ("pranomics2 check", "Run system checks (dependencies, GPU, disk, refs)"),
        ("pranomics2 run", "Run pipeline (auto-detects data or shows menu)"),
        ("pranomics2 report", "Generate interactive HTML report"),
        ("pranomics2 status", "Check pipeline status"),
        ("pranomics2 clean", "Clean temporary files"),
    ]:
        console.print(f"  [cyan]{cmd:<20}[/cyan] {desc}")


def get_user_config() -> PipelineConfig:
    """Load or create user config."""
    if CONFIG_FILE.exists():
        return load_config(CONFIG_FILE)
    cfg = default_config()
    cfg.watch_dir = DEFAULT_DATA_DIR
    cfg.output_dir = DEFAULT_OUTPUT_DIR
    save_config(cfg, CONFIG_FILE)
    return cfg




def show_status(cfg: PipelineConfig) -> None:
    detected = detect_input(cfg.watch_dir)

    console.print(f"\n[bold]Project:[/bold] {DEFAULT_BASE_DIR}")
    console.print(f"[bold]Config:[/bold] {CONFIG_FILE}")

    # Samples
    console.print(f"\n[bold]Samples Detected:[/bold] {detected.sample_count}")
    if detected.file_count > 0:
        table = Table(show_header=True)
        table.add_column("Sample", style="cyan")
        table.add_column("Files", justify="right")
        table.add_column("Path")
        # Note: detected doesn't have per-sample details, just counts
        console.print(f"  [dim]Use 'pranomics2 auto' for detailed sample info[/dim]")
    else:
        console.print("  [yellow]No samples found in data/[/yellow]")
        console.print(f"  Add FASTQ files to: [cyan]{DEFAULT_DATA_DIR}/sample1/[/cyan]")

    # References
    console.print(f"\n[bold]References:[/bold]")
    if detected.genome_path:
        console.print(f"  Genome: [green]{detected.genome_path}[/green]")
    else:
        console.print(f"  Genome: [red]Not found in ref/[/red]")

    if detected.annotation_path:
        console.print(f"  Annotation: [green]{detected.annotation_path}[/green]")
    else:
        console.print(f"  Annotation: [red]Not found in ref/[/red]")

    # Pipeline config
    console.print(f"\n[bold]Pipeline:[/bold] {cfg.library_chemistry}")
    enabled_stages = [s for s, sc in cfg.stages.items() if sc.enabled]
    console.print(f"  Stages: {', '.join(enabled_stages) if enabled_stages else 'None'}")


def run_setup_wizard(cfg: PipelineConfig) -> PipelineConfig:
    """Run interactive setup wizard."""
    console.print("\n[bold]Setup Wizard[/bold] - Configure your analysis\n")
    return run_wizard(cfg)


def show_pipeline_menu(cfg: PipelineConfig) -> None:
    """Show the main pipeline selection menu (7 options)."""
    print_banner()

    from .input_detector import detect_input
    detected = detect_input(cfg.watch_dir)

    console.print()
    console.print(Panel(
        f"[bold]Project:[/bold] {DEFAULT_BASE_DIR}\n"
        f"[bold]Data:[/bold] {detected.sample_count} samples detected\n"
        f"[bold]References:[/bold] {'OK' if detected.genome_path else 'MISSING'}",
        title="[bold]Project Status",
        border_style="cyan",
        padding=(1, 2),
        box=box.SQUARE
    ))

    console.print()
    console.print(Panel(
        Align.center(Text("SELECT ANALYSIS PIPELINE", style="bold white on blue")),
        border_style="blue",
        padding=(1, 4),
        box=box.SQUARE
    ))

    presets = list_presets()

    console.print("\n[bold]AVAILABLE PIPELINES[/bold]\n")
    for i, p in enumerate(presets, 1):
        gpu = " [GPU]" if p.gpu_required else " [CPU]"
        time_str = f" {p.estimated_time}"
        best = f" - {p.best_for}"
        marker = ">>" if i == 1 else "  "
        console.print(f"  [{i}] {marker} {p.name}{gpu} {time_str} - {p.best_for}")

    console.print()
    console.print(Panel(
        "  [c] check   - System checks (dependencies, GPU, disk, refs)\n"
        "  [s] status  - Show pipeline status\n"
        "  [r] report  - Generate HTML report\n"
        "  [q] quit    - Exit",
        title="[bold]UTILITY COMMANDS",
        border_style="blue",
        padding=(1, 2),
        box=box.SQUARE
    ))
    console.print()

    choice = Prompt.ask(
        "Enter number (1-7), or command (c/s/r/q)",
        choices=[str(i) for i in range(1, 8)] + ["c", "s", "r", "q"],
        default="1",
        show_choices=False
    )

    if choice == "q":
        console.print("[cyan]Goodbye![/cyan]")
        raise typer.Exit()
    elif choice == "c":
        run_doctor_check()
        show_pipeline_menu(get_user_config())
    elif choice == "s":
        show_status(get_user_config())
        show_pipeline_menu(get_user_config())
    elif choice == "r":
        generate_report(get_user_config())
        show_pipeline_menu(get_user_config())
    else:
        # Run selected pipeline - apply preset then launch interactive setup
        choice_idx = int(choice) - 1
        if choice_idx < len(list_presets()):
            preset = list_presets()[choice_idx]
            cfg = get_user_config()
            from .presets import apply_preset
            apply_preset(cfg, preset.id)
            save_config(cfg, CONFIG_FILE)
            console.print(f"[green]Applied preset: {preset.id}[/green]")

            # Run full interactive setup wizard
            from .input_detector import interactive_setup_from_detection, detect_input
            from .config import PipelineConfig, StageConfig, default_config
            detected = detect_input(cfg.watch_dir)
            config_dict = interactive_setup_from_detection(detected)

            # Convert dict to PipelineConfig
            preset_id = config_dict.get("preset", "quick-rna")
            new_cfg = default_config()
            new_cfg.watch_dir = cfg.watch_dir
            new_cfg.output_dir = cfg.output_dir
            new_cfg.library_chemistry = config_dict.get("chemistry", "cDNA")

            # Apply preset
            from .presets import apply_preset
            apply_preset(new_cfg, preset_id)

            # For custom pipeline, override stages/tools
            if preset_id == "custom" and "tools" in config_dict:
                for stage, tool in config_dict["tools"].items():
                    if tool and stage in new_cfg.stages:
                        new_cfg.stages[stage].tools = [tool] if tool != "skip" else []
                        new_cfg.stages[stage].enabled = tool != "skip"

            save_config(new_cfg, CONFIG_FILE)

            # Build environments and start if requested
            if config_dict.get("auto_run"):
                console.print("[green]Building environments and starting analysis...[/green]")
                from .env_manager import build_all_envs
                build_all_envs(new_cfg)
                console.print("[bold green]✓ Environments ready![/bold green]")
                console.print("\nTo run the analysis, launch the TUI:")
                console.print("  [cyan]pranomics2[/cyan]")
                console.print("\nThe TUI will start the watcher, process chunks, and run DEG checkpoints automatically.")
            else:
                console.print("[green]Configuration saved.[/green]")
                console.print("Next steps:")
                console.print("  1. [cyan]pranomics2 env[/cyan]     — build environments")
                console.print("  2. [cyan]pranomics2[/cyan]         — launch TUI to run analysis")


def run_doctor_check() -> None:
    """Run system diagnostics."""
    console.print("\n[bold]System Diagnostics[/bold]")
    result = run_doctor()
    sys_info = result["system"]
    console.print(f"OS: {sys_info.os} {sys_info.arch}")
    console.print(f"Python: {sys_info.python_version}")
    console.print(f"CPU: {sys_info.cpu_count} cores")
    console.print(f"RAM: {sys_info.available_ram_gb:.1f}/{sys_info.total_ram_gb:.1f} GB")
    console.print(f"Disk: {sys_info.disk_free_gb:.1f}/{sys_info.disk_total_gb:.1f} GB free")

    if sys_info.gpu_info:
        for gpu in sys_info.gpu_info:
            console.print(f"GPU: {gpu['name']} ({gpu['memory_mb']} MB)")
    else:
        console.print("GPU: Not detected")

    if result["reference"]:
        ref = result["reference"]
        console.print(f"Ref match: {'OK' if ref.chr_prefix_match else 'MISMATCH'}")
        for e in ref.errors:
            console.print(f"  ERROR: {e}")


@app.command()
def init(
    force: bool = typer.Option(False, "--force", help="Overwrite existing config"),
) -> None:
    """Initialize folders and download reference genomes."""
    ensure_dirs()

    if CONFIG_FILE.exists() and not force:
        console.print(f"[yellow]Config already exists at {CONFIG_FILE}. Use --force to overwrite.[/yellow]")
        raise typer.Exit(1)

    console.print("[bold]Initializing PRANOMICS-2...[/bold]")
    ensure_dirs()

    cfg = default_config()
    cfg.watch_dir = DEFAULT_DATA_DIR
    cfg.output_dir = DEFAULT_OUTPUT_DIR
    save_config(cfg, CONFIG_FILE)

    console.print(f"[green]Created config at {CONFIG_FILE}[/green]")
    console.print(f"[green]Created data dir: {DEFAULT_DATA_DIR}[/green]")
    console.print(f"[green]Created ref dir: {DEFAULT_REF_DIR}[/green]")
    console.print(f"[green]Created output dir: {DEFAULT_OUTPUT_DIR}[/green]")

    # Ask to download references
    if Confirm.ask("Download reference genomes now?", default=True):
        from .ref_manager import show_references, download_reference, load_ref_index
        show_references()
        ref_name = Prompt.ask("Enter reference name (e.g., hg38, ecoli, pf3d7)")
        if ref_name and download_reference(ref_name):
            # Update config with downloaded reference paths
            index = load_ref_index()
            if ref_name in index:
                ref = index[ref_name]
                ref_dir = DEFAULT_REF_DIR / ref_name
                cfg.genome_fa = ref_dir / ref.genome_path
                cfg.annotation_gtf = ref_dir / ref.annotation_path
                save_config(cfg, CONFIG_FILE)
                console.print(f"[green]Config updated with {ref_name} paths[/green]")


@app.command()
def check() -> None:
    """Run system diagnostics (dependencies, GPU, disk, references)."""
    run_doctor_check()


def run_pipeline_with_preset(preset_id: str) -> None:
    """Run pipeline with a specific preset."""
    cfg = get_user_config()
    from .presets import apply_preset
    apply_preset(cfg, preset_id)
    save_config(cfg, CONFIG_FILE)
    console.print(f"[green]Applied preset: {preset_id}[/green]")
    console.print("[yellow]Pipeline execution not yet implemented in CLI. Use TUI for now: `pranomics2`[/yellow]")


@app.command()
def run() -> None:
    """Run pipeline - shows interactive menu to select pipeline."""
    cfg = get_user_config()
    show_pipeline_menu(cfg)


@app.command()
def menu() -> None:
    """Launch interactive CLI menu for setup and configuration."""
    cfg = get_user_config()
    show_pipeline_menu(cfg)


@app.command()
def report(
    config: Path = typer.Option(None, "--config", "-c", help="Pipeline config YAML"),
    output: Path = typer.Option(None, "--output", "-o", help="Output directory for report"),
) -> None:
    """Generate interactive HTML report from pipeline results."""
    cfg = load_config(config) if config else load_config()
    if output:
        cfg.output_dir = output

    console.print("[bold]Generating HTML report...[/bold]")
    try:
        path = generate_report(cfg)
        console.print(f"[green]Report generated: {path}[/green]")
        console.print(f"Open: file://{path.absolute()}")
    except Exception as e:
        console.print(f"[red]Failed to generate report: {e}[/red]")
        raise typer.Exit(1)


@app.command()
def status() -> None:
    """Show pipeline status."""
    cfg = get_user_config()
    show_status(cfg)


@app.command()
def clean() -> None:
    """Clean temporary files."""
    console.print("[yellow]Cleaning temporary files...[/yellow]")
    # TODO: implement cleanup
    console.print("[green]Done[/green]")


@app.command()
def auto(
    path: Path = typer.Argument(DEFAULT_BASE_DIR / "data", help="Path to scan for data"),
) -> None:
    """Auto-detect input data and run recommended pipeline."""
    console.print("[bold]Auto-detecting input data...[/bold]")
    detected = detect_input(path)
    display_detection(detected)

    if detected.sample_count == 0:
        console.print("[red]No samples detected. Add FASTQ/POD5/BAM files to data directory.[/red]")
        raise typer.Exit(1)

    if not detected.has_references:
        console.print("[yellow]References missing. Run 'pranomics2 init' to download.[/yellow]")
        raise typer.Exit(1)

    cfg = get_user_config()
    from .presets import apply_preset
    apply_preset(cfg, detected.suggested_preset)
    cfg.watch_dir = path
    save_config(cfg, CONFIG_FILE)
    console.print(f"[green]Applied preset: {detected.suggested_preset}[/green]")
    console.print("[yellow]Pipeline execution not yet implemented in CLI. Use TUI for now: `pranomics2`[/yellow]")


@app.command()
def setup() -> None:
    """Run interactive configuration wizard."""
    cfg = get_user_config()
    new_cfg = run_setup_wizard(cfg)
    save_config(new_cfg, CONFIG_FILE)
    console.print(f"[green]Configuration saved to {CONFIG_FILE}[/green]")


@app.command()
def env(
    list: bool = typer.Option(False, "--list", "-l", help="List available environments"),
    build: bool = typer.Option(False, "--build", "-b", help="Build all environments"),
) -> None:
    """Manage conda environments."""
    if list:
        envs = list_envs()
        if envs:
            for e in envs:
                console.print(e.name)
        else:
            console.print("No environments found")
    elif build:
        cfg = get_user_config()
        console.print("[bold]Building all environments...[/bold]")
        build_all_envs(cfg)
        console.print("[green]Environments built successfully[/green]")
    else:
        console.print("Use --list or --build")


@app.command()
def sra(
    accession: str = typer.Argument(None, help="SRA accession to download (e.g., SRR26711333)"),
    list: bool = typer.Option(False, "--list", "-l", help="List recommended datasets"),
    output: Path = typer.Option(None, "--output", "-o", help="Output directory"),
    interactive: bool = typer.Option(False, "--interactive", "-i", help="Interactive download wizard"),
) -> None:
    """Download SRA data."""
    if list:
        show_recommended_datasets()
    elif interactive:
        interactive_sra_download()
    elif accession:
        output_dir = output or (DEFAULT_BASE_DIR / "data" / accession)
        files = download_sra(accession, output_dir)
        if files:
            console.print(f"\n[green]Downloaded {len(files)} files to {output_dir}[/green]")
            for f in files:
                console.print(f"  {f.name} ({f.stat().st_size / 1e6:.1f} MB)")
            # Auto-detect
            detected = detect_input(output_dir)
            display_detection(detected)
    else:
        console.print("Provide an accession, use --list, or --interactive")


@app.command()
def cost(
    estimate: str = typer.Option(None, "--estimate", "-e", help="Preset to estimate cost for"),
    samples: int = typer.Option(1, "--samples", "-s", help="Number of samples"),
    provider: str = typer.Option("aws", "--provider", "-p", help="Cloud provider (aws, gcp, azure, local)"),
    summary: bool = typer.Option(False, "--summary", help="Show cost summary from history"),
) -> None:
    """Estimate or show analysis costs."""
    if estimate:
        result = estimate_run_cost(estimate, samples, provider)
        console.print(f"\n[bold]{estimate}[/bold] ({samples} samples, {provider}):")
        console.print(f"  CPU hours: {result['cpu_hours']:.2f}")
        console.print(f"  GPU hours: {result['gpu_hours']:.2f}")
        console.print(f"  Estimated cost: ${result['estimated_cost_usd']:.4f}")
    elif summary:
        tracker = CostTracker(provider)
        tracker.show_summary()
    else:
        show_cost_estimates()


@app.command()
def dockerize(
    output: Path = typer.Option(Path("docker_export"), "--output", "-o", help="Output directory"),
    build: bool = typer.Option(False, "--build", "-b", help="Build Docker image"),
    singularity: bool = typer.Option(False, "--singularity", help="Build Singularity image"),
    push: bool = typer.Option(False, "--push", help="Push to registry"),
    registry: str = typer.Option("", "--registry", "-r", help="Registry to push to"),
) -> None:
    """Export Docker and Singularity definitions."""
    console.print("[bold]Exporting container definitions...[/bold]")

    from . import __version__
    files = export_all_formats(__version__, output_dir=output)
    console.print(f"[green]Files written to {output}[/green]")

    if build:
        config = DockerConfig()
        build_docker_image(config, __version__, push=push, registry=registry)

    if singularity:
        config = DockerConfig()
        build_singularity_image(config, __version__)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", "-v", help="Show version and exit"),
    manual: bool = typer.Option(False, "--manual", help="Show user manual"),
) -> None:
    """PRANOMICS-2: ONT RNA-seq Analysis Pipeline"""
    if manual:
        print_manual()
        raise typer.Exit()

    if version:
        console.print(f"pranomics2 version {__version__}")
        raise typer.Exit()

    # Initialize folders
    ensure_dirs()

    # If no subcommand, always launch TUI (it handles validation internally)
    if ctx.invoked_subcommand is None:
        from .tui import run_tui
        import asyncio
        asyncio.run(run_tui(start_pipeline=True))


@app.command()
def version() -> None:
    """Show version."""
    console.print(f"pranomics2 version {__version__}")


if __name__ == "__main__":
    app()