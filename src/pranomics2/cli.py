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

from . import __version__
from .config import PipelineConfig, StageConfig, ContrastConfig, default_config, load_config, save_config
from .presets import list_presets, apply_preset, get_preset, recommend_preset
from .doctor import run_doctor, get_system_info
from .env_manager import build_all_envs, list_envs
from .report import generate_report
from .tui import run_tui
from .wizard import run_wizard
from .samplesheet import create_samplesheet_wizard, load_samplesheet, samplesheet_status, validate_samplesheet, DEFAULT_SAMPLESHEET
from .ref_manager import list_references, download_reference, add_custom_reference, remove_reference, ref_status, show_references
from .cloud_submit import submit_workflow, interactive_submit_config, SubmitConfig, submit_job, create_submit_scripts
from .docker_export import interactive_docker_config, export_all_formats, build_docker_image, DockerConfig
from .cost_tracker import CostTracker, estimate_run_cost, show_cost_estimates, DEFAULT_PROVIDER
from .input_detector import detect_input, display_detection, interactive_setup_from_detection
from .sra_downloader import download_sra, search_sra

app = typer.Typer(
    name="pranomics2",
    help="ONT RNA-seq analysis pipeline",
    add_completion=False,
    rich_markup_mode="rich",
    no_args_is_help=False,
    invoke_without_command=True,
)
console = Console()

# Standard folder structure
DEFAULT_BASE_DIR = Path.home() / "pranomics2_data"
DATA_DIR = DEFAULT_BASE_DIR / "data"
REF_DIR = DEFAULT_BASE_DIR / "ref"
OUTPUT_DIR = DEFAULT_BASE_DIR / "output"
CONFIG_FILE = DEFAULT_BASE_DIR / "config.yaml"


def ensure_dirs() -> None:
    """Create standard directory structure."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    REF_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def print_banner() -> None:
    console.print(Panel.fit(
        "[bold cyan]PRANOMICS-2[/bold cyan] - ONT RNA-seq Analysis Pipeline\n"
        "[dim]Simple • Automated • Reproducible[/dim]",
        border_style="cyan"
    ))


def print_manual() -> None:
    """Display user manual."""
    print_banner()
    console.print("\n[bold]QUICK START[/bold]")
    console.print("""
1. [cyan]pranomics2 init[/cyan]     - Set up folders & download reference genomes
2. [cyan]pranomics2[/cyan]          - Launch interactive menu (or run with data present)
3. [cyan]pranomics2 report[/cyan]   - Generate HTML report after analysis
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

    console.print("[bold]PRESET PIPELINES[/bold]")
    presets = list_presets()
    table = Table(show_header=True, header_style="bold")
    table.add_column("#", style="cyan", width=3)
    table.add_column("Name", style="bold")
    table.add_column("Best For")
    table.add_column("Time")
    for i, p in enumerate(presets, 1):
        table.add_row(str(i), p.name, p.description, p.estimated_time)
    console.print(table)

    console.print("[bold]COMMANDS[/bold]")
    cmds = [
        ("pranomics2", "Main menu / auto-run if data exists"),
        ("pranomics2 init", "Initialize folders & download references"),
        ("pranomics2 setup", "Interactive configuration wizard"),
        ("pranomics2 doctor", "System check (GPU, disk, references)"),
        ("pranomics2 env", "Build conda environments"),
        ("pranomics2 report", "Generate interactive HTML report"),
        ("pranomics2 status", "Check pipeline status"),
        ("pranomics2 clean", "Clean temporary files"),
    ]
    for cmd, desc in cmds:
        console.print(f"  [cyan]{cmd:<20}[/cyan] {desc}")


def get_user_config() -> PipelineConfig:
    """Load or create user config."""
    if CONFIG_FILE.exists():
        return load_config(CONFIG_FILE)
    cfg = default_config()
    cfg.watch_dir = DATA_DIR
    cfg.output_dir = OUTPUT_DIR
    save_config(cfg, CONFIG_FILE)
    return cfg


def auto_detect_data(cfg: PipelineConfig) -> dict:
    """Auto-detect samples and references."""
    result = {"samples": [], "genome": None, "annotation": None}

    # Detect FASTQ samples in data/
    if DATA_DIR.exists():
        for sample_dir in DATA_DIR.iterdir():
            if sample_dir.is_dir():
                fastq_files = list(sample_dir.glob("*.fastq*")) + list(sample_dir.glob("*.fq*"))
                fastq_files += list(sample_dir.glob("*.bam")) + list(sample_dir.glob("*.pod5"))
                if fastq_files:
                    result["samples"].append({
                        "id": sample_dir.name,
                        "path": str(sample_dir),
                        "files": [str(f) for f in fastq_files],
                        "count": len(fastq_files)
                    })

    # Detect references in ref/
    if REF_DIR.exists():
        genomes = list(REF_DIR.glob("*.fa*")) + list(REF_DIR.glob("*.fasta*"))
        annotations = list(REF_DIR.glob("*.gtf*")) + list(REF_DIR.glob("*.gff*"))
        if genomes:
            result["genome"] = str(genomes[0])
        if annotations:
            result["annotation"] = str(annotations[0])

    return result


def show_status(cfg: PipelineConfig) -> None:
    """Show current pipeline status."""
    detected = auto_detect_data(cfg)

    console.print(f"\n[bold]Project:[/bold] {DEFAULT_BASE_DIR}")
    console.print(f"[bold]Config:[/bold] {CONFIG_FILE}")

    # Samples
    console.print(f"\n[bold]Samples Detected:[/bold] {len(detected['samples'])}")
    if detected['samples']:
        table = Table(show_header=True)
        table.add_column("Sample", style="cyan")
        table.add_column("Files", justify="right")
        table.add_column("Path")
        for s in detected['samples']:
            table.add_row(s['id'], str(s['count']), s['path'])
        console.print(table)
    else:
        console.print("  [yellow]No samples found in data/[/yellow]")
        console.print(f"  Add FASTQ files to: [cyan]{DATA_DIR}/sample1/[/cyan]")

    # References
    console.print(f"\n[bold]References:[/bold]")
    if detected['genome']:
        console.print(f"  Genome: [green]{detected['genome']}[/green]")
    else:
        console.print(f"  Genome: [red]Not found in ref/[/red]")

    if detected['annotation']:
        console.print(f"  Annotation: [green]{detected['annotation']}[/green]")
    else:
        console.print(f"  Annotation: [red]Not found in ref/[red]")

    # Pipeline config
    console.print(f"\n[bold]Pipeline:[/bold] {cfg.library_chemistry}")
    enabled_stages = [s for s, sc in cfg.stages.items() if sc.enabled]
    console.print(f"  Stages: {', '.join(enabled_stages) if enabled_stages else 'None'}")


def run_setup_wizard(cfg: PipelineConfig) -> PipelineConfig:
    """Run interactive setup wizard."""
    console.print("\n[bold]Setup Wizard[/bold] - Configure your analysis\n")
    return run_wizard(cfg)


def select_preset(cfg: PipelineConfig) -> PipelineConfig:
    """Interactive preset selection."""
    presets = list_presets()

    console.print("\n[bold]Select Analysis Pipeline[/bold]")
    console.print("[1] Quick RNA-seq (gene-level DE)        [2] Full Isoform Discovery")
    console.print("[3] Direct RNA-seq (native)              [4] Modification Discovery")
    console.print("[5] Clinical Fast-track                  [6] Comprehensive (All)")
    console.print("[7] Custom (step-by-step wizard)")
    console.print("[0] Back")

    choice = IntPrompt.ask("Choice", default=1, choices=[str(i) for i in range(8)])

    if choice == 0:
        return cfg

    preset_map = {
        1: "quick-rna",
        2: "full-isoseq",
        3: "drna-native",
        4: "mod-discovery",
        5: "clinical-fast",
        6: "comprehensive",
    }

    if choice == 7:
        return run_setup_wizard(cfg)

    preset_id = preset_map[choice]
    apply_preset(cfg, preset_id)

    # Auto-set chemistry
    preset = get_preset(preset_id)
    if preset:
        cfg.library_chemistry = preset.chemistry

    save_config(cfg, CONFIG_FILE)
    console.print(f"\n[green]✓ Applied preset: {preset.name}[/green]")
    return cfg


def download_references() -> None:
    """Download common reference genomes."""
    console.print("\n[bold]Download Reference Genomes[/bold]")
    console.print("[1] Human (GRCh38)          [2] Mouse (GRCm39)")
    console.print("[3] P. falciparum 3D7       [4] E. coli MG1655")
    console.print("[5] Yeast S288C             [6] Custom URL")
    console.print("[0] Back")

    choice = IntPrompt.ask("Choice", default=0, choices=[str(i) for i in range(7)])

    urls = {
        1: ("Human GRCh38", "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/GCF_000001405.40_GRCh38.p14/GCF_000001405.40_GRCh38.p14_genomic.fna.gz", "https://ftp.ebi.ac.uk/pub/databases/gencode/Gencode_human/release_47/gencode.v47.annotation.gtf.gz"),
        2: ("Mouse GRCm39", "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/635/GCF_000001635.27_GRCm39/GCF_000001635.27_GRCm39_genomic.fna.gz", "https://ftp.ebi.ac.uk/pub/databases/gencode/Gencode_mouse/release_M34/gencode.vM34.annotation.gtf.gz"),
        3: ("P. falciparum 3D7", "https://plasmodb.org/common/downloads/Current_Release/Pfalciparum3D7/fasta/data/PlasmoDB-68_Pfalciparum3D7_Genome.fasta", "https://plasmodb.org/common/downloads/Current_Release/Pfalciparum3D7/gff/data/PlasmoDB-68_Pfalciparum3D7.gff"),
        4: ("E. coli MG1655", "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/005/845/GCF_000005845.2_ASM584v2/GCF_000005845.2_ASM584v2_genomic.fna.gz", "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/005/845/GCF_000005845.2_ASM584v2/GCF_000005845.2_ASM584v2_genomic.gff.gz"),
        5: ("Yeast S288C", "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/146/045/GCF_000146045.2_R64/GCF_000146045.2_R64_genomic.fna.gz", "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/146/045/GCF_000146045.2_R64/GCF_000146045.2_R64_genomic.gff.gz"),
    }

    if choice in urls:
        name, genome_url, annot_url = urls[choice]
        console.print(f"\nDownloading {name}...")
        REF_DIR.mkdir(parents=True, exist_ok=True)

        import gzip
        import urllib.request

        # Download genome
        genome_path = REF_DIR / "genome.fa"
        console.print(f"  Genome: {genome_url}")
        urllib.request.urlretrieve(genome_url, str(genome_path) + ".gz")
        with gzip.open(str(genome_path) + ".gz", 'rb') as f_in:
            with open(genome_path, 'wb') as f_out:
                shutil.copyfileobj(f_in, f_out)
        os.remove(str(genome_path) + ".gz")

        # Download annotation
        annot_path = REF_DIR / "annotation.gtf"
        console.print(f"  Annotation: {annot_url}")
        urllib.request.urlretrieve(annot_url, str(annot_path) + ".gz")
        with gzip.open(str(annot_path) + ".gz", 'rb') as f_in:
            with open(annot_path, 'wb') as f_out:
                shutil.copyfileobj(f_in, f_out)
        os.remove(str(annot_path) + ".gz")

        console.print(f"[green]✓ Downloaded to {REF_DIR}[/green]")


def build_environments(cfg: PipelineConfig) -> None:
    """Build conda environments for enabled stages."""
    console.print("\n[bold]Building Environments[/bold]")
    enabled = [s for s, sc in cfg.stages.items() if sc.enabled and sc.tools]

    if not enabled:
        console.print("[yellow]No stages with tools enabled. Run setup first.[/yellow]")
        return

    console.print(f"Stages: {', '.join(enabled)}")
    if not Confirm.ask("Continue?", default=True):
        return

    try:
        result = build_all_envs(cfg)
        for stage, path in result.items():
            console.print(f"  [green]✓ {stage}: {path}[/green]")
    except Exception as e:
        console.print(f"[red]Failed: {e}[/red]")


def run_pipeline(cfg: PipelineConfig) -> None:
    """Run the analysis pipeline."""
    detected = auto_detect_data(cfg)

    if not detected['samples']:
        console.print("[red]No samples found! Add FASTQ files to data/[/red]")
        return

    if not detected['genome'] or not detected['annotation']:
        console.print("[red]Missing references! Run 'init' to download or add to ref/[/red]")
        return

    # Update config with detected paths
    cfg.watch_dir = DATA_DIR
    cfg.output_dir = OUTPUT_DIR
    cfg.genome_fa = Path(detected['genome'])
    cfg.annotation_gtf = Path(detected['annotation'])
    save_config(cfg, CONFIG_FILE)

    console.print(f"\n[bold]Starting Analysis[/bold]")
    console.print(f"Samples: {len(detected['samples'])}")
    console.print(f"Genome: {cfg.genome_fa}")
    console.print(f"Output: {OUTPUT_DIR}")

    if Confirm.ask("\nLaunch interactive TUI?", default=True):
        asyncio.run(run_tui(CONFIG_FILE, start_pipeline=True))
    else:
        console.print("Use 'pranomics2 run' for headless mode (not yet implemented)")


def generate_html_report(cfg: PipelineConfig) -> None:
    """Generate interactive HTML report."""
    console.print("\n[bold]Generating Report[/bold]")
    try:
        path = generate_report(cfg)
        console.print(f"[green]✓ Report: {path}[/green]")
        console.print(f"Open: file://{path.absolute()}")
    except Exception as e:
        console.print(f"[red]Failed: {e}[/red]")


def run_doctor_check(cfg: PipelineConfig) -> None:
    """Run system diagnostics."""
    console.print("\n[bold]System Diagnostics[/bold]")
    result = run_doctor(
        fasta=cfg.genome_fa if cfg.genome_fa and cfg.genome_fa.exists() else None,
        gtf=cfg.annotation_gtf if cfg.annotation_gtf and cfg.annotation_gtf.exists() else None,
    )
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
        console.print("GPU: None detected")

    if result["reference"]:
        ref = result["reference"]
        console.print(f"Ref match: {'OK' if ref.chr_prefix_match else 'MISMATCH'}")


def main_menu() -> None:
    """Main interactive menu."""
    ensure_dirs()
    cfg = get_user_config()

    print_banner()
    show_status(cfg)

    while True:

        console.print("\n[bold]MENU[/bold]")
        console.print("  [1] Run Analysis          [2] Configure Pipeline")
        console.print("  [3] Samplesheet           [4] References")
        console.print("  [5] Download References   [6] Build Environments")
        console.print("  [7] System Check (Doctor) [8] Generate Report")
        console.print("  [9] Submit to Cluster     [10] Docker/Singularity")
        console.print("  [11] Cost Tracking        [12] DEG Contrasts")
        console.print("  [13] Download from SRA    [14] View Manual")
        console.print("  [0] Exit")

        choice = Prompt.ask("Select", choices=[str(i) for i in range(15)], default="1")

        if choice == "0":
            console.print("[cyan]Goodbye![/cyan]")
            break
        elif choice == "1":
            run_pipeline(cfg)
        elif choice == "2":
            cfg = select_preset(cfg)
        elif choice == "3":
            create_samplesheet_wizard()
        elif choice == "4":
            show_references()
        elif choice == "5":
            download_references()
        elif choice == "6":
            build_environments(cfg)
        elif choice == "7":
            run_doctor_check(cfg)
        elif choice == "8":
            generate_html_report(cfg)
        elif choice == "9":
            submit_workflow(cfg_file=CONFIG_FILE)
        elif choice == "10":
            export_all_formats(__version__)
        elif choice == "11":
            tracker = CostTracker()
            tracker.show_summary()
        elif choice == "12":
            # Contrast management
            pass
        elif choice == "13":
            from .sra_downloader import interactive_sra_download
            interactive_sra_download()
        elif choice == "14":
            print_manual()

        # Refresh status after action
        print_banner()
        show_status(cfg)


# ─── Samplesheet Commands ───

@app.command()
def samplesheet(
    create: bool = typer.Option(False, "--create", "-c", help="Create/edit samplesheet"),
    validate: bool = typer.Option(False, "--validate", "-v", help="Validate samplesheet"),
    path: Path = typer.Option(None, "--path", "-p", help="Samplesheet path"),
) -> None:
    """Manage samplesheet."""
    p = path or DEFAULT_SAMPLESHEET
    if create:
        create_samplesheet_wizard(p)
    elif validate:
        ok, msgs = validate_samplesheet(p)
        if ok:
            console.print("[green]✓ Samplesheet valid[/green]")
        else:
            console.print("[red]✗ Samplesheet invalid:[/red]")
            for m in msgs:
                console.print(f"  [red]{m}[/red]")
        raise typer.Exit()
    else:
        st = samplesheet_status(p)
        if st["exists"]:
            console.print(f"[green]Samplesheet: {st['path']}[/green]")
            console.print(f"  Samples: {st['n_samples']}, Conditions: {st['n_conditions']}")
            for c, n in st["conditions"].items():
                console.print(f"  {c}: {n} samples")
        else:
            console.print("[yellow]No samplesheet found[/yellow]")


# ─── Reference Manager Commands ───

@app.command()
def ref(
    list_: bool = typer.Option(False, "--list", "-l", help="List references"),
    add: str = typer.Option(None, "--add", "-a", help="Download reference (name)"),
    custom: bool = typer.Option(False, "--custom", help="Add custom reference"),
    remove: str = typer.Option(None, "--remove", "-r", help="Remove reference"),
    status: bool = typer.Option(False, "--status", "-s", help="Show reference status"),
) -> None:
    """Manage reference genomes."""
    if list_:
        show_references()
    elif add:
        download_reference(add)
    elif custom:
        add_custom_reference()
    elif remove:
        remove_reference(remove)
    elif status:
        st = ref_status()
        console.print(f"Total: {st['total']}, Installed: {st['installed']}, Default: {st['default'] or 'None'}")
    else:
        show_references()


# ─── Cloud Submit Commands ───

@app.command()
def submit(
    config: Path = typer.Option(None, "--config", "-c", help="Pipeline config"),
    scheduler: str = typer.Option("slurm", "--scheduler", "-s", help="Scheduler (slurm, pbs, local)"),
    partition: str = typer.Option("gpu", "--partition", "-p", help="Partition/queue"),
    time: str = typer.Option("24:00:00", "--time", "-t", help="Walltime"),
    cpus: int = typer.Option(8, "--cpus", help="CPUs per task"),
    memory: str = typer.Option("64G", "--memory", "-m", help="Memory"),
    gpus: int = typer.Option(1, "--gpus", help="GPUs"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show script without submitting"),
    interactive: bool = typer.Option(False, "--interactive", "-i", help="Interactive config"),
) -> None:
    """Submit pipeline to cluster."""
    cfg_file = config or CONFIG_FILE
    if interactive:
        config_obj = interactive_submit_config()
        submit_job(config_obj, cfg_file.parent, cfg_file)
    else:
        submit_workflow(cfg_file, scheduler, partition, time, cpus, memory, gpus, dry_run)


@app.command()
def submit_scripts(
    config: Path = typer.Option(None, "--config", "-c", help="Pipeline config"),
    output: Path = typer.Option(None, "--output", "-o", help="Output directory"),
) -> None:
    """Generate submission scripts for all schedulers."""
    cfg_file = config or CONFIG_FILE
    out_dir = output or (cfg_file.parent / "submit")
    create_submit_scripts(cfg_file, out_dir)


# ─── Docker/Singularity Export ───

@app.command()
def dockerize(
    output: Path = typer.Option(None, "--output", "-o", help="Output directory"),
    build: bool = typer.Option(False, "--build", help="Build image after export"),
    push: bool = typer.Option(False, "--push", help="Push to registry"),
    registry: str = typer.Option("", "--registry", help="Registry URL"),
    singularity: bool = typer.Option(False, "--singularity", help="Build Singularity image"),
    interactive: bool = typer.Option(False, "--interactive", "-i", help="Interactive config"),
) -> None:
    """Export Docker/Singularity container."""
    if interactive:
        config = interactive_docker_config()
    else:
        config = DockerConfig()

    if output:
        export_all_formats(__version__, output_dir=output)
        console.print(f"[green]Export files written to {output}[/green]")

    if build:
        build_docker_image(config, __version__, push=push, registry=registry)

    if singularity:
        from .docker_export import build_singularity_image
        build_singularity_image(config, __version__)


# ─── Cost Tracking ───

@app.command()
def cost(
    summary: bool = typer.Option(False, "--summary", "-s", help="Show cost summary"),
    estimate: str = typer.Option(None, "--estimate", "-e", help="Estimate cost for preset"),
    provider: str = typer.Option("aws", "--provider", help="Cloud provider (aws, gcp, azure, local)"),
    samples: int = typer.Option(1, "--samples", help="Number of samples for estimate"),
) -> None:
    """Cost tracking and estimation."""
    tracker = CostTracker(provider=provider)

    if estimate:
        est = estimate_run_cost(estimate, samples, provider)
        console.print(f"[bold]{estimate}[/bold] ({samples} samples, {provider}):")
        console.print(f"  CPU hours: {est['cpu_hours']:.2f}")
        console.print(f"  GPU hours: {est['gpu_hours']:.2f}")
        console.print(f"  Estimated cost: ${est['estimated_cost_usd']:.4f}")
    elif summary:
        tracker.show_summary()
    else:
        show_cost_estimates()


# ─── Multi-contrast DEG ───

@app.command()
def contrast(
    add: bool = typer.Option(False, "--add", "-a", help="Add contrast"),
    list_: bool = typer.Option(False, "--list", "-l", help="List contrasts"),
    remove: str = typer.Option(None, "--remove", "-r", help="Remove contrast by name"),
) -> None:
    """Manage DEG contrasts."""
    cfg = load_config()
    if add:
        name = Prompt.ask("Contrast name (e.g., Treated_vs_Control)")
        num = Prompt.ask("Numerator condition")
        denom = Prompt.ask("Denominator condition")
        desc = Prompt.ask("Description", default="")
        cfg.contrasts.append(ContrastConfig(name=name, numerator=num, denominator=denom, description=desc))
        save_config(cfg)
        console.print(f"[green]Added contrast: {name}[/green]")
    elif list_:
        if cfg.contrasts:
            table = Table(show_header=True)
            table.add_column("Name", style="cyan")
            table.add_column("Numerator")
            table.add_column("Denominator")
            table.add_column("Description")
            for c in cfg.contrasts:
                table.add_row(c.name, c.numerator, c.denominator, c.description)
            console.print(table)
        else:
            console.print("[yellow]No contrasts defined[/yellow]")
    elif remove:
        cfg.contrasts = [c for c in cfg.contrasts if c.name != remove]
        save_config(cfg)
        console.print(f"[green]Removed contrast: {remove}[/green]")


# ─── SRA Downloader Commands ───

@app.command()
def sra(
    accession: str = typer.Argument(None, help="SRA accession (e.g., SRR26711333)"),
    output: Path = typer.Option(None, "--output", "-o", help="Output directory"),
    split: bool = typer.Option(True, "--split/--no-split", help="Split paired-end reads"),
    gzip: bool = typer.Option(True, "--gzip/--no-gzip", help="Compress output"),
    threads: int = typer.Option(4, "--threads", "-t", help="Number of threads"),
    list_datasets: bool = typer.Option(False, "--list", "-l", help="Show recommended datasets"),
) -> None:
    """Download ONT RNA-seq data from NCBI SRA."""
    from .sra_downloader import (
        check_fasterq_dump, install_sratoolkit, download_sra,
        interactive_sra_download, show_recommended_datasets
    )

    if list_datasets:
        from .sra_downloader import show_recommended_datasets
        show_recommended_datasets()
        return

    if not check_fasterq_dump():
        if Confirm.ask("fasterq-dump not found. Install sra-tools via conda?", default=True):
            subprocess.run(["conda", "install", "-c", "bioconda", "sra-tools", "-y"], check=True)
        else:
            raise typer.Exit(1)

    if accession:
        out_dir = output or (DATA_DIR / accession)
        files = download_sra(accession, out_dir, split, gzip)
        if files:
            console.print(f"\n[green]✓ Downloaded {len(files)} files to {out_dir}[/green]")
            for f in files:
                console.print(f"  {f.name} ({f.stat().st_size / 1e6:.1f} MB)")
    else:
        interactive_sra_download()


@app.command()
def sra_search(
    query: str = typer.Argument(..., help="Search query (e.g., 'E. coli ONT RNA-seq')"),
    max_results: int = typer.Option(10, "--max", help="Max results"),
) -> None:
    """Search SRA for ONT RNA-seq datasets."""
    from .sra_downloader import search_sra
    results = search_sra(query, max_results)
    if results:
        table = Table(show_header=True)
        table.add_column("Accession", style="cyan")
        table.add_column("Title")
        for r in results:
            table.add_row(r.get("accession", ""), r.get("title", ""))
        console.print(table)
    else:
        console.print("[yellow]No results or NCBI E-utilities not installed[/dim]")
        console.print("Install edirect: conda install -c bioconda edirect")


# ─── Auto-Detection Command ───

@app.command()
def auto(
    path: Path = typer.Argument(None, help="Path to sequencing data (default: ~/pranomics2_data/data)"),
    run: bool = typer.Option(False, "--run", "-r", help="Auto-run after detection"),
) -> None:
    """Auto-detect input data and configure pipeline."""
    data_path = path or DATA_DIR
    console.print(f"[bold]Scanning: {data_path}[/bold]\n")

    detected = detect_input(data_path)
    display_detection(detected)

    config = interactive_setup_from_detection(detected)

    # Apply preset
    cfg = load_config()
    from .presets import apply_preset
    apply_preset(cfg, config["preset"])
    cfg.library_chemistry = config.get("chemistry", "cDNA")
    cfg.watch_dir = data_path
    save_config(cfg)

    console.print(f"\n[green]✓ Configuration saved with preset: {config['preset']}[/green]")
    console.print(f"  Watch dir: {data_path}")
    console.print(f"  Chemistry: {config.get('chemistry', 'cDNA')}")

    # Ask to build environments
    if Confirm.ask("\nBuild conda environments now?", default=True):
        from .env_manager import build_all_envs
        build_all_envs(cfg)

    # Ask to run
    if run or Confirm.ask("\nStart analysis now?", default=False):
        from .tui import run_tui
        import asyncio
        asyncio.run(run_tui(CONFIG_FILE, start_pipeline=True))


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    init: bool = typer.Option(False, "--init", help="Initialize folders & download references"),
    setup: bool = typer.Option(False, "--setup", help="Run configuration wizard"),
    doctor: bool = typer.Option(False, "--doctor", help="Run system diagnostics"),
    env: bool = typer.Option(False, "--env", help="Build conda environments"),
    report: bool = typer.Option(False, "--report", help="Generate HTML report"),
    status: bool = typer.Option(False, "--status", help="Show pipeline status"),
    manual: bool = typer.Option(False, "--manual", help="Show user manual"),
    version: bool = typer.Option(False, "--version", "-v", help="Show version"),
) -> None:
    # If a subcommand was invoked, don't run the main callback logic
    if ctx.invoked_subcommand:
        return
    """PRANOMICS-2: ONT RNA-seq Analysis Pipeline"""
    if version:
        console.print(f"pranomics2 v{__version__}")
        raise typer.Exit()

    # Initialize folders
    ensure_dirs()
    cfg = get_user_config()

    # Handle subcommands
    if init:
        download_references()
        raise typer.Exit()
    if setup:
        cfg = run_setup_wizard(cfg)
        save_config(cfg, CONFIG_FILE)
        raise typer.Exit()
    if doctor:
        run_doctor_check(cfg)
        raise typer.Exit()
    if env:
        build_environments(cfg)
        raise typer.Exit()
    if report:
        generate_html_report(cfg)
        raise typer.Exit()
    if status:
        show_status(cfg)
        raise typer.Exit()
    if manual:
        print_manual()
        raise typer.Exit()

    # No subcommand: check if data exists, auto-run or show menu
    detected = auto_detect_data(cfg)

    if detected['samples'] and detected['genome'] and detected['annotation']:
        # Data ready: auto-run
        console.print("[green]Data detected! Starting analysis...[/green]")
        run_pipeline(cfg)
    else:
        # No data: show menu (manual available via option 7)
        if not any([init, setup, doctor, env, report, status, manual]):
            main_menu()


if __name__ == "__main__":
    app()