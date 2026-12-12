from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    conda_channels: tuple[str, ...]
    conda_packages: tuple[str, ...]
    pip_packages: tuple[str, ...] = field(default_factory=tuple)
    binary_check: str | None = None
    version_flag: str = "--version"
    description: str = ""
    is_r_script: bool = False
    is_binary_download: bool = False
    download_url: str | None = None
    binary_name: str | None = None

    def env_name(self, stage: str) -> str:
        return f"pranomics2-{stage}-{self.name}"


STAGE_TOOLS: dict[str, dict[str, ToolSpec]] = {
    "basecall": {
        "none": ToolSpec(
            name="none",
            conda_channels=(),
            conda_packages=(),
            binary_check=None,
            description="Input already FASTQ/BAM (no basecalling)",
        ),
        "dorado": ToolSpec(
            name="dorado",
            conda_channels=(),
            conda_packages=(),
            binary_check="dorado",
            is_binary_download=True,
            download_url="https://cdn.oxfordnanopore.com/software/analysis/dorado-0.9.0-linux-x64.tar.gz",
            binary_name="dorado",
            description="ONT official basecaller (binary download, not in conda)",
        ),
        "pod5": ToolSpec(
            name="pod5",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("pod5",),
            binary_check="pod5",
            description="POD5 file manipulation",
        ),
    },
    "qc": {
        "nanoplot": ToolSpec(
            name="nanoplot",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("nanoplot",),
            binary_check="NanoPlot",
            description="Quality control plots for Oxford Nanopore data",
        ),
        "pycoqc": ToolSpec(
            name="pycoqc",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("pycoqc",),
            binary_check="pycoQC",
            description="Quality control for ONT basecalled data",
        ),
        "chopper": ToolSpec(
            name="chopper",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("chopper",),
            binary_check="chopper",
            description="FASTQ filtering and trimming",
        ),
        "pychopper": ToolSpec(
            name="pychopper",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("pychopper",),
            binary_check="pychopper",
            description="Full-length cDNA chimera detection",
        ),
    },
    "align": {
        "minimap2": ToolSpec(
            name="minimap2",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("minimap2", "samtools"),
            binary_check="minimap2",
            description="Splice-aware alignment with samtools",
        ),
        "skip": ToolSpec(
            name="skip",
            conda_channels=(),
            conda_packages=(),
            binary_check=None,
            description="Skip alignment (input already aligned BAM)",
        ),
    },
    "quant": {
        "featurecounts": ToolSpec(
            name="featurecounts",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("subread",),
            binary_check="featureCounts",
            description="Read summarization for genomic features",
        ),
        "oarfish": ToolSpec(
            name="oarfish",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("oarfish",),
            binary_check="oarfish",
            description="Fast transcript quantification for ONT",
        ),
        "bambu": ToolSpec(
            name="bambu",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("bioconductor-bambu",),
            binary_check=None,
            is_r_script=True,
            description="Isoform discovery and quantification (R/Bioconductor)",
        ),
        "isoquant": ToolSpec(
            name="isoquant",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("isoquant",),
            binary_check="isoquant",
            description="Isoform quantification and annotation",
        ),
        "stringtie2": ToolSpec(
            name="stringtie2",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("stringtie",),
            binary_check="stringtie",
            description="Transcript assembly and quantification",
        ),
    },
    "deg": {
        "deseq2": ToolSpec(
            name="deseq2",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("bioconductor-deseq2", "bioconductor-apeglm"),
            binary_check=None,
            is_r_script=True,
            description="Differential gene expression with DESeq2 + apeglm",
        ),
        "edger": ToolSpec(
            name="edger",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("bioconductor-edger",),
            binary_check=None,
            is_r_script=True,
            description="Differential expression with edgeR",
        ),
        "limma_voom": ToolSpec(
            name="limma_voom",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("bioconductor-limma", "bioconductor-edger"),
            binary_check=None,
            is_r_script=True,
            description="Linear models for RNA-seq with voom",
        ),
    },
    "splice_enrich": {
        "iswitch": ToolSpec(
            name="iswitch",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("bioconductor-isoformswitchanalyzer",),
            binary_check=None,
            is_r_script=True,
            description="Isoform switching analysis with IsoformSwitchAnalyzeR",
        ),
        "dexseq": ToolSpec(
            name="dexseq",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("bioconductor-dexseq",),
            binary_check=None,
            is_r_script=True,
            description="Differential exon usage with DEXSeq",
        ),
        "clusterprofiler": ToolSpec(
            name="clusterprofiler",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("bioconductor-clusterprofiler", "bioconductor-org.hs.eg.db", "bioconductor-fgsea"),
            binary_check=None,
            is_r_script=True,
            description="Functional enrichment with clusterProfiler + fgsea",
        ),
    },
    "mods": {
        "modkit": ToolSpec(
            name="modkit",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("ont-modkit",),
            binary_check="modkit",
            description="Modified base detection from ONT data",
        ),
        "m6anet": ToolSpec(
            name="m6anet",
            conda_channels=("bioconda", "conda-forge"),
            conda_packages=("m6anet",),
            binary_check="m6anet",
            description="m6A modification detection",
        ),
    },
}

DEFAULT_STAGE_ORDER = [
    "basecall",
    "qc",
    "align",
    "quant",
    "deg",
    "splice_enrich",
    "mods",
]


def get_stage_tools(stage: str) -> dict[str, ToolSpec]:
    return STAGE_TOOLS.get(stage, {})


def get_all_tools() -> dict[str, dict[str, ToolSpec]]:
    return STAGE_TOOLS


def get_tool_spec(stage: str, tool: str) -> ToolSpec | None:
    return STAGE_TOOLS.get(stage, {}).get(tool)


def list_available_tools() -> list[tuple[str, str]]:
    result = []
    for stage in DEFAULT_STAGE_ORDER:
        for tool in STAGE_TOOLS.get(stage, {}):
            result.append((stage, tool))
    return result