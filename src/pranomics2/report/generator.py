from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, BaseLoader
from .templates import MASTER_TEMPLATE, SECTION_TEMPLATES
from ..config import PipelineConfig
from ..state import StateDB


class ReportGenerator:
    def __init__(self, config: PipelineConfig, state_db: StateDB | None = None):
        self.config = config
        self.state_db = state_db
        self.report_dir = config.output_dir / "report"
        self.sections = self._get_enabled_sections()

    def _get_enabled_sections(self) -> list[str]:
        sections = ["summary"]
        stage_tools = {s: self.config.stages.get(s, {}).tools for s in self.config.stages}

        if stage_tools.get("qc"):
            sections.append("qc")
        if stage_tools.get("align"):
            sections.append("align")
        if stage_tools.get("quant"):
            sections.append("quant")
        if stage_tools.get("deg"):
            sections.extend(["deg", "checkpoints", "watch_genes"])
        if stage_tools.get("splice_enrich"):
            sections.extend(["iswitch", "dexseq", "enrichment"])
        if stage_tools.get("mods"):
            sections.append("mods")

        sections.extend(["system", "index"])
        return sections

    def generate(self) -> Path:
        self.report_dir.mkdir(parents=True, exist_ok=True)

        # Collect all section data
        section_data = {}
        for section in self.sections:
            if section == "index":
                continue
            section_data[section] = self._collect_section_data(section)

        # Generate each section HTML
        section_html = {}
        for section in self.sections:
            if section == "index":
                continue
            section_html[section] = self._render_section(section, section_data[section])

        # Generate master index.html
        self._generate_index(section_data, section_html)

        return self.report_dir / "index.html"

    def _render_section(self, section: str, data: dict[str, Any]) -> str:
        template = SECTION_TEMPLATES.get(section)
        if not template:
            return f"<div class='p-6'><p class='text-gray-500'>No template for section: {section}</p></div>"

        # Render with Jinja2
        env = Environment(loader=BaseLoader())
        t = env.from_string(template)
        return t.render(
            data=data,
            config={
                "name": self.config.name,
                "chemistry": self.config.library_chemistry,
                "watch_dir": str(self.config.watch_dir),
                "output_dir": str(self.config.output_dir),
                "genome_fa": str(self.config.genome_fa) if self.config.genome_fa else None,
                "annotation_gtf": str(self.config.annotation_gtf) if self.config.annotation_gtf else None,
                "samplesheet": str(self.config.samplesheet) if self.config.samplesheet else None,
                "threads": self.config.threads,
                "memory_gb": self.config.memory_gb,
                "deg_checkpoint_threshold": self.config.deg_checkpoint_threshold,
                "watch_genes": self.config.watch_genes,
                "stages": {s: {"enabled": sc.enabled, "tools": sc.tools} for s, sc in self.config.stages.items()},
            }
        )

    def _generate_index(self, section_data: dict[str, Any], section_html: dict[str, str]) -> None:
        summary = section_data.get("summary", {})
        system = section_data.get("system", {})

        summary_stats = {
            "n_samples": self._count_samples(),
            "n_stages_enabled": sum(1 for s in self.config.stages.values() if s.enabled),
            "n_tools_total": sum(len(s.tools) for s in self.config.stages.values() if s.enabled),
        }

        # Build index template with all sections embedded
        html = MASTER_TEMPLATE.safe_substitute(
            pipeline_name=self.config.name,
            chemistry=self.config.library_chemistry,
            generated_at=datetime.now().isoformat(),
            sections=json.dumps([s for s in self.sections if s not in ["index", "summary"]]),
            summary_stats=json.dumps(summary_stats),
            data=json.dumps(summary),
            section_html=json.dumps(section_html),
            section_data=json.dumps(section_data),
        )

        (self.report_dir / "index.html").write_text(html)

    def _count_samples(self) -> int:
        if self.config.samplesheet and self.config.samplesheet.exists():
            try:
                import csv
                with self.config.samplesheet.open() as f:
                    return max(0, sum(1 for _ in csv.reader(f)) - 1)
            except Exception:
                pass
        return 0

    def _collect_section_data(self, section: str) -> dict[str, Any]:
        collectors = {
            "summary": self._collect_summary,
            "qc": self._collect_qc,
            "align": self._collect_align,
            "quant": self._collect_quant,
            "deg": self._collect_deg,
            "checkpoints": self._collect_checkpoints,
            "watch_genes": self._collect_watch_genes,
            "iswitch": self._collect_iswitch,
            "dexseq": self._collect_dexseq,
            "enrichment": self._collect_enrichment,
            "mods": self._collect_mods,
            "system": self._collect_system,
        }
        return collectors.get(section, lambda: {})()

    def _collect_summary(self) -> dict[str, Any]:
        return {
            "pipeline_name": self.config.name,
            "chemistry": self.config.library_chemistry,
            "watch_dir": str(self.config.watch_dir),
            "output_dir": str(self.config.output_dir),
            "genome": str(self.config.genome_fa) if self.config.genome_fa else "N/A",
            "annotation": str(self.config.annotation_gtf) if self.config.annotation_gtf else "N/A",
            "samplesheet": str(self.config.samplesheet) if self.config.samplesheet else "N/A",
            "threads": self.config.threads,
            "memory_gb": self.config.memory_gb,
            "deg_threshold": self.config.deg_checkpoint_threshold,
            "watch_genes": self.config.watch_genes,
            "stages": {
                s: {"enabled": sc.enabled, "tools": sc.tools}
                for s, sc in self.config.stages.items()
            },
        }

    def _collect_qc(self) -> dict[str, Any]:
        samples_dir = self.config.output_dir / "samples"
        samples = []
        if samples_dir.exists():
            for sample_dir in samples_dir.iterdir():
                if sample_dir.is_dir():
                    nanoplot_dir = sample_dir / "nanoplot"
                    pycoqc_file = sample_dir / "pycoqc.html"
                    samples.append({
                        "name": sample_dir.name,
                        "nanoplot": nanoplot_dir.exists(),
                        "pycoqc": pycoqc_file.exists(),
                    })
        return {"samples": samples}

    def _collect_align(self) -> dict[str, Any]:
        samples_dir = self.config.output_dir / "samples"
        samples = []
        if samples_dir.exists():
            for sample_dir in samples_dir.iterdir():
                if sample_dir.is_dir():
                    for bam in sample_dir.glob("*.bam"):
                        samples.append({"name": sample_dir.name, "bam": str(bam)})
        return {"samples": samples}

    def _collect_quant(self) -> dict[str, Any]:
        counts_file = self.config.output_dir / "master_gene_counts.tsv"
        tx_file = self.config.output_dir / "master_transcript_counts.tsv"
        return {
            "gene_counts": str(counts_file) if counts_file.exists() else None,
            "transcript_counts": str(tx_file) if tx_file.exists() else None,
        }

    def _collect_deg(self) -> dict[str, Any]:
        deg_dir = self.config.output_dir / "deg_checkpoints"
        results = []
        if deg_dir.exists():
            for method_dir in deg_dir.iterdir():
                if method_dir.is_dir():
                    sig_file = method_dir / f"{method_dir.name}_significant_degs.tsv"
                    all_file = method_dir / f"{method_dir.name}_all_genes.tsv"
                    volcano = method_dir / f"{method_dir.name}_volcano.pdf"
                    pca = method_dir / f"{method_dir.name}_pca.pdf"
                    results.append({
                        "method": method_dir.name,
                        "significant_file": str(sig_file) if sig_file.exists() else None,
                        "all_file": str(all_file) if all_file.exists() else None,
                        "volcano": str(volcano) if volcano.exists() else None,
                        "pca": str(pca) if pca.exists() else None,
                    })
        return {"methods": results}

    def _collect_checkpoints(self) -> dict[str, Any]:
        return {"checkpoints": []}

    def _collect_watch_genes(self) -> dict[str, Any]:
        return {"genes": self.config.watch_genes}

    def _collect_iswitch(self) -> dict[str, Any]:
        iswitch_dir = self.config.output_dir / "isoform_checkpoints"
        return {"path": str(iswitch_dir) if iswitch_dir.exists() else None}

    def _collect_dexseq(self) -> dict[str, Any]:
        return {"available": False}

    def _collect_enrichment(self) -> dict[str, Any]:
        return {"available": False}

    def _collect_mods(self) -> dict[str, Any]:
        return {"available": False}

    def _collect_system(self) -> dict[str, Any]:
        from ..doctor import get_system_info
        sys_info = get_system_info()
        return {
            "os": f"{sys_info.os} {sys_info.arch}",
            "python": sys_info.python_version,
            "cpu_count": sys_info.cpu_count,
            "cpu_freq_mhz": sys_info.cpu_freq_mhz,
            "ram_total_gb": sys_info.total_ram_gb,
            "ram_available_gb": sys_info.available_ram_gb,
            "disk_total_gb": sys_info.disk_total_gb,
            "disk_free_gb": sys_info.disk_free_gb,
            "gpus": sys_info.gpu_info,
        }


def generate_report(config: PipelineConfig, state_db: StateDB | None = None) -> Path:
    generator = ReportGenerator(config, state_db)
    return generator.generate()