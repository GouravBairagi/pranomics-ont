from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .config import PipelineConfig, StageConfig
from .registry import DEFAULT_STAGE_ORDER


@dataclass(frozen=True)
class PresetPipeline:
    id: str
    name: str
    description: str
    chemistry: str  # cDNA, dRNA, DNA
    stages: dict[str, StageConfig]
    tags: list[str] = field(default_factory=list)
    estimated_time: str = ""
    gpu_required: bool = False
    best_for: str = ""
    tools: list[str] = field(default_factory=list)


PRESETS: dict[str, PresetPipeline] = {
    "quick-rna": PresetPipeline(
        id="quick-rna",
        name="🎯 Quick RNA-seq (cDNA)",
        description="Standard gene-level differential expression. Fast, minimal dependencies.",
        chemistry="cDNA",
        tags=["gene-level", "fast", "standard", "beginner-friendly"],
        estimated_time="30-60 min per sample",
        gpu_required=False,
        best_for="Quick gene-level analysis, beginners, standard cDNA",
        stages={
            "basecall": StageConfig(enabled=True, tools=["none"]),
            "qc": StageConfig(enabled=True, tools=["nanoplot"]),
            "align": StageConfig(enabled=True, tools=["minimap2"]),
            "quant": StageConfig(enabled=True, tools=["featurecounts"]),
            "deg": StageConfig(enabled=True, tools=["deseq2"]),
            "splice_enrich": StageConfig(enabled=False, tools=[]),
            "mods": StageConfig(enabled=False, tools=[]),
        },
    ),
    "full-isoseq": PresetPipeline(
        id="full-isoseq",
        name="🔬 Full Isoform Discovery (cDNA)",
        description="Complete isoform analysis: novel transcripts, switching, enrichment.",
        chemistry="cDNA",
        tags=["isoform-level", "novel-discovery", "comprehensive", "publication-ready"],
        estimated_time="2-4 hours per sample",
        gpu_required=False,
        best_for="Novel isoform discovery, publication-ready analysis",
        stages={
            "basecall": StageConfig(enabled=True, tools=["none"]),
            "qc": StageConfig(enabled=True, tools=["nanoplot", "pycoqc"]),
            "align": StageConfig(enabled=True, tools=["minimap2"]),
            "quant": StageConfig(enabled=True, tools=["featurecounts", "bambu"]),
            "deg": StageConfig(enabled=True, tools=["deseq2"]),
            "splice_enrich": StageConfig(enabled=True, tools=["iswitch", "clusterprofiler"]),
            "mods": StageConfig(enabled=False, tools=[]),
        },
    ),
    "drna-native": PresetPipeline(
        id="drna-native",
        name="🧬 Direct RNA-seq (dRNA)",
        description="Native RNA analysis: no cDNA synthesis bias, native modifications.",
        chemistry="dRNA",
        tags=["direct-rna", "native", "modifications", "no-amplification"],
        estimated_time="1-2 hours per sample",
        gpu_required=False,
        best_for="Direct RNA, native modifications, no amplification bias",
        stages={
            "basecall": StageConfig(enabled=True, tools=["none"]),
            "qc": StageConfig(enabled=True, tools=["nanoplot"]),
            "align": StageConfig(enabled=True, tools=["minimap2"]),
            "quant": StageConfig(enabled=True, tools=["oarfish", "featurecounts"]),
            "deg": StageConfig(enabled=True, tools=["deseq2"]),
            "splice_enrich": StageConfig(enabled=True, tools=["dexseq", "clusterprofiler"]),
            "mods": StageConfig(enabled=False, tools=[]),
        },
    ),
    "mod-discovery": PresetPipeline(
        id="mod-discovery",
        name="🧪 Modification Discovery",
        description="Epitranscriptomics focus: modified bases, m6A, signal-level analysis.",
        chemistry="dRNA",
        tags=["modifications", "m6A", "epitranscriptomics", "signal-level"],
        estimated_time="2-3 hours per sample",
        gpu_required=False,
        best_for="Modified base detection, m6A analysis, signal-level",
        stages={
            "basecall": StageConfig(enabled=True, tools=["dorado"]),
            "qc": StageConfig(enabled=True, tools=["nanoplot", "pycoqc"]),
            "align": StageConfig(enabled=True, tools=["minimap2"]),
            "quant": StageConfig(enabled=True, tools=["featurecounts"]),
            "deg": StageConfig(enabled=True, tools=["deseq2"]),
            "splice_enrich": StageConfig(enabled=False, tools=[]),
            "mods": StageConfig(enabled=True, tools=["modkit", "m6anet"]),
        },
    ),
    "clinical-fast": PresetPipeline(
        id="clinical-fast",
        name="🏥 Clinical Fast-track",
        description="Minimal viable pipeline for diagnostic/clinical use. Gene-level only.",
        chemistry="cDNA",
        tags=["clinical", "diagnostic", "fast", "minimal", "reproducible"],
        estimated_time="20-40 min per sample",
        gpu_required=False,
        best_for="Clinical diagnostics, minimal viable, fast turnaround",
        stages={
            "basecall": StageConfig(enabled=True, tools=["none"]),
            "qc": StageConfig(enabled=True, tools=["nanoplot"]),
            "align": StageConfig(enabled=True, tools=["minimap2"]),
            "quant": StageConfig(enabled=True, tools=["featurecounts"]),
            "deg": StageConfig(enabled=True, tools=["deseq2"]),
            "splice_enrich": StageConfig(enabled=False, tools=[]),
            "mods": StageConfig(enabled=False, tools=[]),
        },
    ),
    "comprehensive": PresetPipeline(
        id="comprehensive",
        name="📊 Comprehensive (Everything)",
        description="All stages enabled with recommended tools. Maximum insight, maximum compute.",
        chemistry="cDNA",
        tags=["comprehensive", "all-stages", "maximum-insight", "resource-intensive"],
        estimated_time="4-8 hours per sample",
        gpu_required=True,
        best_for="Maximum insight, resource-intensive, publication-ready",
        stages={
            "basecall": StageConfig(enabled=True, tools=["dorado"]),
            "qc": StageConfig(enabled=True, tools=["nanoplot", "pycoqc", "chopper"]),
            "align": StageConfig(enabled=True, tools=["minimap2"]),
            "quant": StageConfig(enabled=True, tools=["featurecounts", "oarfish", "isoquant"]),
            "deg": StageConfig(enabled=True, tools=["deseq2", "edger"]),
            "splice_enrich": StageConfig(enabled=True, tools=["iswitch", "dexseq", "clusterprofiler"]),
            "mods": StageConfig(enabled=True, tools=["modkit"]),
        },
    ),
    "custom": PresetPipeline(
        id="custom",
        name="Custom Pipeline",
        description="Build your own pipeline - select tools for each stage manually.",
        chemistry="cDNA",
        tags=["custom", "advanced", "full-control"],
        estimated_time="Variable",
        gpu_required=False,
        best_for="Advanced users who want full control over tool selection",
        stages={},
        tools=[],
    ),
}


def get_preset(preset_id: str) -> PresetPipeline | None:
    return PRESETS.get(preset_id)


def list_presets() -> list[PresetPipeline]:
    return list(PRESETS.values())


def apply_preset(config: PipelineConfig, preset_id: str) -> PipelineConfig:
    preset = get_preset(preset_id)
    if not preset:
        raise ValueError(f"Unknown preset: {preset_id}")

    config.library_chemistry = preset.chemistry
    for stage in DEFAULT_STAGE_ORDER:
        if stage in preset.stages:
            config.stages[stage] = preset.stages[stage]
        else:
            config.stages[stage] = StageConfig(enabled=False, tools=[])
    return config


def recommend_preset(
    chemistry: str | None = None,
    goal: str | None = None,
    has_gpu: bool = False,
    time_budget: str | None = None,
) -> list[PresetPipeline]:
    """Recommend presets based on user context."""
    scored = []
    for preset in PRESETS.values():
        score = 0
        reasons = []

        if chemistry and preset.chemistry == chemistry:
            score += 3
            reasons.append(f"Matches {chemistry} chemistry")

        if goal:
            if goal in preset.tags:
                score += 2
                reasons.append(f"Matches goal: {goal}")

        if has_gpu and preset.gpu_required:
            score += 1
            reasons.append("Uses GPU (Dorado)")

        if time_budget == "fast" and "fast" in preset.tags:
            score += 2
            reasons.append("Optimized for speed")

        if time_budget == "comprehensive" and "comprehensive" in preset.tags:
            score += 2
            reasons.append("Comprehensive analysis")

        scored.append((score, preset, reasons))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [p for _, p, _ in scored[:3]]


def get_preset_summary(preset: PresetPipeline) -> str:
    lines = [
        f"  {preset.name}",
        f"  {preset.description}",
        f"  Chemistry: {preset.chemistry} | Time: {preset.estimated_time} | GPU: {'Yes' if preset.gpu_required else 'No'}",
        f"  Stages: {', '.join([s for s, c in preset.stages.items() if c.enabled])}",
        f"  Tags: {', '.join(preset.tags)}",
    ]
    return "\n".join(lines)