from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table
from rich.panel import Panel

console = Console()


def check_fasterq_dump() -> bool:
    """Check if fasterq-dump is available."""
    try:
        result = subprocess.run(["fasterq-dump", "--version"], capture_output=True, text=True)
        return result.returncode == 0
    except FileNotFoundError:
        return False


def install_sratoolkit() -> bool:
    """Guide user to install sra-tools."""
    console.print(Panel.fit(
        "[bold yellow]sra-tools not found[/bold yellow]\n\n"
        "Install with:\n"
        "  [cyan]conda install -c bioconda sra-tools[/cyan]\n"
        "or\n"
        "  [cyan]wget https://ftp-trace.ncbi.nlm.nih.gov/sra/sdk/current/sratoolkit.current-ubuntu64.tar.gz[/cyan]",
        border_style="yellow"
    ))
    return False


def download_sra(
    accession: str,
    output_dir: Path,
    split_files: bool = True,
    gzip_output: bool = True,
    threads: int = 4,
    max_size_mb: Optional[int] = None,
) -> list[Path]:
    """Download SRA accession using fasterq-dump."""
    if not check_fasterq_dump():
        if not install_sratoolkit():
            return []

    output_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        "fasterq-dump",
        accession,
        "--outdir", str(output_dir),
        "--threads", str(threads),
    ]

    if split_files:
        cmd.append("--split-files")
    if max_size_mb:
        cmd.extend(["--max-size", str(max_size_mb)])

    console.print(f"[cyan]Downloading {accession}...[/cyan]")
    console.print(f"Command: {' '.join(cmd)}")

    try:
        result = subprocess.run(cmd, check=True, capture_output=True, text=True)
        console.print(f"[green]✓ Download complete[/green]")
        if result.stdout:
            console.print(result.stdout)
    except subprocess.CalledProcessError as e:
        console.print(f"[red]Download failed: {e.stderr}[/red]")
        return []

    # Compress if requested (fasterq-dump outputs uncompressed FASTQ)
    if gzip_output:
        for fq in output_dir.glob("*.fastq"):
            subprocess.run(["gzip", "-f", str(fq)], check=True)

    # Find downloaded files
    files = list(output_dir.glob(f"{accession}*.fastq*"))
    if not files:
        files = list(output_dir.glob("*.fastq*"))
    return files


def search_sra(query: str, max_results: int = 10) -> list[dict]:
    """Search SRA using esearch/efetch via NCBI E-utilities."""
    try:
        # Search for accessions
        search_cmd = [
            "esearch", "-db", "sra", "-query", query,
            "-retmax", str(max_results)
        ]
        search_result = subprocess.run(search_cmd, capture_output=True, text=True, check=True)

        # Extract IDs
        import xml.etree.ElementTree as ET
        root = ET.fromstring(search_result.stdout)
        ids = [id_elem.text for id_elem in root.findall(".//Id")]

        if not ids:
            return []

        # Fetch details
        fetch_cmd = ["efetch", "-db", "sra", "-id", ",".join(ids), "-format", "xml"]
        fetch_result = subprocess.run(fetch_cmd, capture_output=True, text=True, check=True)

        # Parse results from fetch_result.stdout
        import xml.etree.ElementTree as ET
        fetch_root = ET.fromstring(fetch_result.stdout)
        results = []
        for id_elem in fetch_root.findall(".//Id"):
            results.append({
                "accession": id_elem.text,
                "query": query,
            })
        return results

    except (subprocess.CalledProcessError, FileNotFoundError):
        console.print("[yellow]NCBI E-utilities (esearch/efetch) not available. Install edirect or use web search.[/yellow]")
        return []


def interactive_sra_download() -> None:
    """Interactive SRA download wizard."""
    console.print(Panel.fit("[bold cyan]SRA Data Downloader[/bold cyan]", border_style="cyan"))

    if not check_fasterq_dump():
        if Confirm.ask("Install sra-tools via conda?", default=True):
            subprocess.run(["conda", "install", "-c", "bioconda", "sra-tools", "-y"], check=True)
        else:
            return

    # Get accession
    accession = Prompt.ask("SRA Accession (e.g., SRR26711333)")
    if not accession:
        return

    output_dir = Path(Prompt.ask("Output directory", default=str(Path.home() / "pranomics2_data" / "data" / accession)))

    split_files = Confirm.ask("Split paired-end reads into separate files?", default=True)
    gzip_output = Confirm.ask("Compress output with gzip?", default=True)
    threads = IntPrompt.ask("Threads", default=4)

    files = download_sra(accession, output_dir, split_files, gzip_output, threads)

    if files:
        console.print(f"\n[green]Downloaded {len(files)} files to {output_dir}[/green]")
        for f in files:
            console.print(f"  {f.name} ({f.stat().st_size / 1e6:.1f} MB)")

        # Auto-detect and suggest pipeline
        if Confirm.ask("\nRun auto-detection on downloaded data?", default=True):
            from .input_detector import detect_input, display_detection
            detected = detect_input(output_dir)
            display_detection(detected)
    else:
        console.print("[red]No files downloaded[/red]")


def list_recent_ont_rna(max_results: int = 20) -> list[dict]:
    """Search for recent ONT RNA-seq datasets."""
    # This would use NCBI E-utilities if available
    # For now, return curated list of known small datasets
    return [
        {"accession": "SRR26711333", "organism": "E. coli", "chemistry": "cDNA", "reads": "124K", "size": "~200MB"},
        {"accession": "SRR26711332", "organism": "E. coli", "chemistry": "cDNA", "reads": "262K", "size": "~423MB"},
        {"accession": "SRR26711331", "organism": "E. coli", "chemistry": "cDNA", "reads": "166K", "size": "~271MB"},
        {"accession": "SRR16572013", "organism": "P. falciparum", "chemistry": "dRNA", "reads": "582K", "size": "~373MB"},
        {"accession": "SRR35270149", "organism": "P. falciparum", "chemistry": "dRNA", "reads": "2.7M", "size": "~1.1GB"},
    ]


def show_recommended_datasets() -> None:
    """Display recommended small ONT RNA-seq datasets."""
    console.print(Panel.fit("[bold cyan]Recommended Small ONT RNA-seq Datasets[/bold cyan]", border_style="cyan"))

    datasets = list_recent_ont_rna()

    table = Table(show_header=True)
    table.add_column("Accession", style="cyan")
    table.add_column("Organism")
    table.add_column("Chemistry")
    table.add_column("Reads")
    table.add_column("Size")
    table.add_column("Best For")

    for d in datasets:
        table.add_row(
            d["accession"],
            d["organism"],
            d["chemistry"],
            d["reads"],
            d["size"],
            "Quick test" if "124K" in d["reads"] else "Full test"
        )

    console.print(table)
    console.print("\n[dim]Download with: pranomics2 sra <accession>[/dim]")