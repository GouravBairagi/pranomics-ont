from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator


class StageConfig(BaseModel):
    enabled: bool = True
    tools: list[str] = Field(default_factory=list)
    env_name: str | None = None
    conda_channels: list[str] = Field(default_factory=list)
    extra_args: dict[str, Any] = Field(default_factory=dict)


class ContrastConfig(BaseModel):
    """DEG contrast configuration."""
    name: str
    numerator: str  # condition name (e.g., "Treated")
    denominator: str  # condition name (e.g., "Control")
    description: str = ""


DEFAULT_BASE_DIR = Path.home() / "pranomics2_data"
DEFAULT_DATA_DIR = DEFAULT_BASE_DIR / "data"
DEFAULT_OUTPUT_DIR = DEFAULT_BASE_DIR / "output"
DEFAULT_REF_DIR = DEFAULT_BASE_DIR / "ref"

class PipelineConfig(BaseModel):
    name: str = "pranomics2"
    watch_dir: Path = Field(default_factory=lambda: DEFAULT_DATA_DIR)
    output_dir: Path = Field(default_factory=lambda: DEFAULT_OUTPUT_DIR)
    genome_fa: Path | None = None
    annotation_gtf: Path | None = None
    samplesheet: Path | None = None
    library_chemistry: Literal["cDNA", "dRNA"] = "cDNA"
    watch_genes: list[str] = Field(default_factory=list)
    deg_checkpoint_threshold: int = Field(default=250000, ge=1000)
    threads: int = Field(default=8, ge=1)
    memory_gb: int = Field(default=32, ge=1)
    stages: dict[str, StageConfig] = Field(default_factory=dict)
    contrasts: list[ContrastConfig] = Field(default_factory=list)  # Multi-contrast DEG
    cloud_provider: str = "local"  # local, aws, gcp, azure

    @field_validator(
        "watch_dir", "output_dir", "genome_fa", "annotation_gtf", "samplesheet", mode="before"
    )
    @classmethod
    def expand_paths(cls, v: str | Path | None) -> Path | None:
        if v is None:
            return None
        return Path(os.path.expanduser(str(v))).resolve()

    def model_dump_yaml(self) -> str:
        data = self.model_dump(mode="json")
        for key in ("watch_dir", "output_dir", "genome_fa", "annotation_gtf", "samplesheet"):
            if data.get(key):
                data[key] = str(data[key])
        return yaml.safe_dump(data, sort_keys=False)


DEFAULT_STAGE_ORDER = [
    "basecall",
    "qc",
    "align",
    "quant",
    "deg",
    "splice_enrich",
    "mods",
]


def default_config() -> PipelineConfig:
    stages = {stage: StageConfig() for stage in DEFAULT_STAGE_ORDER}
    return PipelineConfig(stages=stages)


CONFIG_DIR = Path(os.environ.get("PRANOMICS2_CONFIG_DIR") or os.environ.get("PRAANOMICS2_CONFIG_DIR", Path.home() / ".pranomics2"))
CONFIG_PATH = CONFIG_DIR / "pipeline_config.yaml"


def load_config(path: Path | None = None) -> PipelineConfig:
    cfg_path = path or CONFIG_PATH
    if not cfg_path.exists():
        return default_config()
    with cfg_path.open("r") as f:
        data = yaml.safe_load(f) or {}
    for key in ("watch_dir", "output_dir", "genome_fa", "annotation_gtf", "samplesheet"):
        if key in data and data[key]:
            data[key] = Path(os.path.expanduser(data[key])).resolve()
    # Auto-set reference paths if not present but files exist
    if not data.get("genome_fa"):
        genome_path = DEFAULT_REF_DIR / "genome.fa"
        if genome_path.exists():
            data["genome_fa"] = genome_path
    if not data.get("annotation_gtf"):
        annot_path = DEFAULT_REF_DIR / "annotation.gtf"
        if annot_path.exists():
            data["annotation_gtf"] = annot_path
    return PipelineConfig(**data)


def save_config(cfg: PipelineConfig, path: Path | None = None) -> None:
    cfg_path = path or CONFIG_PATH
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with cfg_path.open("w") as f:
        f.write(cfg.model_dump_yaml())