from __future__ import annotations

import gzip
import json
import shutil
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table

console = Console()

REF_DIR = Path.home() / "pranomics2_data" / "ref"
REF_INDEX_FILE = REF_DIR / "references.json"


@dataclass
class ReferenceGenome:
    name: str
    species: str
    genome_path: str
    annotation_path: str
    source: str
    version: str = ""
    description: str = ""
    is_default: bool = False


BUILTIN_REFERENCES = {
    "hg38": ReferenceGenome(
        name="hg38",
        species="Homo sapiens",
        genome_path="genome.fa",
        annotation_path="annotation.gtf",
        source="NCBI + GENCODE",
        version="GRCh38.p14 / v47",
        description="Human reference genome",
    ),
    "mm39": ReferenceGenome(
        name="mm39",
        species="Mus musculus",
        genome_path="genome.fa",
        annotation_path="annotation.gtf",
        source="NCBI + GENCODE",
        version="GRCm39 / vM34",
        description="Mouse reference genome",
    ),
    "pf3d7": ReferenceGenome(
        name="pf3d7",
        species="Plasmodium falciparum 3D7",
        genome_path="genome.fa",
        annotation_path="annotation.gtf",
        source="NCBI RefSeq",
        version="ASM276v1",
        description="Malaria parasite 3D7 strain",
    ),
    "ecoli": ReferenceGenome(
        name="ecoli",
        species="Escherichia coli MG1655",
        genome_path="genome.fa",
        annotation_path="annotation.gtf",
        source="NCBI RefSeq",
        version="ASM584v2",
        description="E. coli K-12 MG1655",
    ),
    "scerevisiae": ReferenceGenome(
        name="scerevisiae",
        species="Saccharomyces cerevisiae S288C",
        genome_path="genome.fa",
        annotation_path="annotation.gtf",
        source="NCBI RefSeq",
        version="R64",
        description="Baker's yeast",
    ),
}

DOWNLOAD_URLS = {
    "hg38": {
        "genome": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/405/GCF_000001405.40_GRCh38.p14/GCF_000001405.40_GRCh38.p14_genomic.fna.gz",
        "annotation": "https://ftp.ebi.ac.uk/pub/databases/gencode/Gencode_human/release_47/gencode.v47.annotation.gtf.gz",
    },
    "mm39": {
        "genome": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/001/635/GCF_000001635.27_GRCm39/GCF_000001635.27_GRCm39_genomic.fna.gz",
        "annotation": "https://ftp.ebi.ac.uk/pub/databases/gencode/Gencode_mouse/release_M34/gencode.vM34.annotation.gtf.gz",
    },
    "pf3d7": {
        "genome": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/002/765/GCF_000002765.3_ASM276v1/GCF_000002765.3_ASM276v1_genomic.fna.gz",
        "annotation": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/002/765/GCF_000002765.3_ASM276v1/GCF_000002765.3_ASM276v1_genomic.gff.gz",
    },
    "ecoli": {
        "genome": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/005/845/GCF_000005845.2_ASM584v2/GCF_000005845.2_ASM584v2_genomic.fna.gz",
        "annotation": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/005/845/GCF_000005845.2_ASM584v2/GCF_000005845.2_ASM584v2_genomic.gff.gz",
    },
    "scerevisiae": {
        "genome": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/146/045/GCF_000146045.2_R64/GCF_000146045.2_R64_genomic.fna.gz",
        "annotation": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/000/146/045/GCF_000146045.2_R64/GCF_000146045.2_R64_genomic.gff.gz",
    },
}


def load_ref_index() -> dict[str, ReferenceGenome]:
    """Load reference index from JSON."""
    if not REF_INDEX_FILE.exists():
        return {}
    with REF_INDEX_FILE.open() as f:
        data = json.load(f)
    return {k: ReferenceGenome(**v) for k, v in data.items()}


def save_ref_index(index: dict[str, ReferenceGenome]) -> None:
    """Save reference index to JSON."""
    REF_DIR.mkdir(parents=True, exist_ok=True)
    data = {k: v.__dict__ for k, v in index.items()}
    with REF_INDEX_FILE.open("w") as f:
        json.dump(data, f, indent=2)


def list_references() -> list[ReferenceGenome]:
    """List all available references (built-in + custom)."""
    index = load_ref_index()
    refs = []

    # Built-in
    for ref in BUILTIN_REFERENCES.values():
        ref_dir = REF_DIR / ref.name
        ref.is_default = ref_dir.exists() and (ref_dir / ref.genome_path).exists()
        refs.append(ref)

    # Custom
    for name, ref in index.items():
        if name not in BUILTIN_REFERENCES:
            refs.append(ref)

    return refs


def show_references() -> None:
    """Display available references in a table."""
    refs = list_references()

    console.print(Panel.fit("[bold cyan]Reference Genomes[/bold cyan]", border_style="cyan"))

    table = Table(show_header=True)
    table.add_column("#", style="cyan", width=3)
    table.add_column("Name", style="bold")
    table.add_column("Species")
    table.add_column("Status", width=10)
    table.add_column("Source")
    table.add_column("Description")

    for i, ref in enumerate(refs, 1):
        status = "[green]✓ Installed[/green]" if ref.is_default else "[yellow]Not installed[/yellow]"
        table.add_row(str(i), ref.name, ref.species, status, ref.source, ref.description)

    console.print(table)


def download_reference(name: str, custom_urls: Optional[dict] = None) -> bool:
    """Download and install a reference genome."""
    if name in BUILTIN_REFERENCES:
        ref = BUILTIN_REFERENCES[name]
        urls = DOWNLOAD_URLS.get(name, {})
    elif name in load_ref_index():
        ref = load_ref_index()[name]
        urls = custom_urls or {}
    else:
        console.print(f"[red]Unknown reference: {name}[/red]")
        return False

    if not urls.get("genome") or not urls.get("annotation"):
        console.print(f"[red]No download URLs for {name}[/red]")
        return False

    ref_dir = REF_DIR / name
    ref_dir.mkdir(parents=True, exist_ok=True)

    genome_path = ref_dir / ref.genome_path
    annot_path = ref_dir / ref.annotation_path

    console.print(f"\nDownloading {ref.name} ({ref.species})...")

    try:
        # Download genome
        console.print(f"  Genome: {urls['genome']}")
        _download_and_extract(urls["genome"], genome_path)

        # Download annotation
        console.print(f"  Annotation: {urls['annotation']}")
        _download_and_extract(urls["annotation"], annot_path)

        # Update index
        index = load_ref_index()
        ref.is_default = True
        index[name] = ref
        save_ref_index(index)

        console.print(f"[green]✓ {name} installed to {ref_dir}[/green]")
        return True

    except Exception as e:
        console.print(f"[red]Failed: {e}[/red]")
        return False


def _download_and_extract(url: str, out_path: Path) -> None:
    """Download .gz file and extract."""
    gz_path = out_path.with_suffix(out_path.suffix + ".gz")
    urllib.request.urlretrieve(url, gz_path)

    with gzip.open(gz_path, 'rb') as f_in:
        with open(out_path, 'wb') as f_out:
            shutil.copyfileobj(f_in, f_out)

    gz_path.unlink(missing_ok=True)


def add_custom_reference() -> bool:
    """Interactive wizard to add custom reference."""
    console.print(Panel.fit("[bold cyan]Add Custom Reference[/bold cyan]", border_style="cyan"))

    name = Prompt.ask("Short name (e.g., myorg_hg38)", default="custom")
    if name in BUILTIN_REFERENCES or name in load_ref_index():
        console.print("[red]Name already exists![/red]")
        return False

    species = Prompt.ask("Species name", default="Custom organism")
    genome_url = Prompt.ask("Genome FASTA URL (.gz)")
    annot_url = Prompt.ask("Annotation GTF/GFF URL (.gz)")
    genome_file = Prompt.ask("Genome filename", default="genome.fa")
    annot_file = Prompt.ask("Annotation filename", default="annotation.gtf")
    source = Prompt.ask("Source description", default="Custom")
    version = Prompt.ask("Version", default="")
    description = Prompt.ask("Description", default="")

    urls = {"genome": genome_url, "annotation": annot_url}

    ref = ReferenceGenome(
        name=name,
        species=species,
        genome_path=genome_file,
        annotation_path=annot_file,
        source=source,
        version=version,
        description=description,
    )

    # Download
    if download_reference(name, urls):
        # Update with custom metadata
        index = load_ref_index()
        index[name] = ref
        save_ref_index(index)
        return True
    return False


def remove_reference(name: str) -> bool:
    """Remove a reference genome."""
    if name in BUILTIN_REFERENCES:
        console.print("[yellow]Cannot remove built-in reference (only uninstalls files)[/yellow]")

    ref_dir = REF_DIR / name
    if ref_dir.exists():
        if Confirm.ask(f"Remove {name} from {ref_dir}?", default=False):
            shutil.rmtree(ref_dir)
            console.print(f"[green]Removed {name}[/green]")

    index = load_ref_index()
    if name in index:
        del index[name]
        save_ref_index(index)
        return True
    return False


def get_default_reference() -> Optional[ReferenceGenome]:
    """Get the default (first installed) reference."""
    for ref in list_references():
        if ref.is_default:
            return ref
    return None


def ref_status() -> dict:
    """Get reference status for display."""
    refs = list_references()
    installed = [r for r in refs if r.is_default]
    return {
        "total": len(refs),
        "installed": len(installed),
        "default": installed[0].name if installed else None,
    }


from rich.panel import Panel