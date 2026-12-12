from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from textual.app import ComposeResult
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.widgets import Button, Checkbox, Label, ProgressBar, Static, Input, Select
from textual.events import Click

from pranomics2.config import PipelineConfig, StageConfig, load_config, save_config
from pranomics2.registry import get_all_tools, DEFAULT_STAGE_ORDER, list_available_tools
from pranomics2.env_manager import build_all_envs_async


@dataclass
class ToolCheckbox:
    stage: str
    tool: str
    checkbox: Checkbox


class SetupScreen(Container):
    DEFAULT_CSS = """
    SetupScreen {
      layout: vertical;
      padding: 1;
    }
    #setup-title {
      text-style: bold;
      color: $primary;
      margin-bottom: 1;
    }
    #stage-setup {
      height: 1fr;
      border: solid $primary;
      padding: 1;
      overflow-y: auto;
    }
    #stage-setup Label {
      margin-top: 1;
      text-style: bold;
    }
    #stage-setup Checkbox {
      margin-left: 2;
    }
    #install-progress {
      height: 5;
      border: solid $primary;
      padding: 1;
      margin-top: 1;
    }
    #config-inputs {
      margin-bottom: 1;
    }
    #config-inputs Input, #config-inputs Select {
      margin-bottom: 1;
    }
    """

    def __init__(self, config: PipelineConfig, on_config_change: callable = None):
        super().__init__(id="setup-screen")
        self.config = config
        self.on_config_change = on_config_change
        self.tool_checkboxes: list[ToolCheckbox] = []
        self._install_task: asyncio.Task | None = None

    def compose(self) -> ComposeResult:
        yield Label("Tool Selection & Configuration", id="setup-title")

        with Container(id="config-inputs"):
            yield Input(placeholder="Watch directory", value=str(self.config.watch_dir), id="input-watch-dir")
            yield Input(placeholder="Output directory", value=str(self.config.output_dir), id="input-output-dir")
            yield Input(placeholder="Genome FASTA", value=str(self.config.genome_fa) if self.config.genome_fa else "", id="input-genome-fa")
            yield Input(placeholder="Annotation GTF", value=str(self.config.annotation_gtf) if self.config.annotation_gtf else "", id="input-annotation-gtf")
            yield Input(placeholder="Samplesheet CSV", value=str(self.config.samplesheet) if self.config.samplesheet else "", id="input-samplesheet")
            yield Select([("cDNA", "cDNA"), ("dRNA", "dRNA")], value=self.config.library_chemistry, id="select-chemistry")
            yield Input(placeholder="Watch genes (comma-separated)", value=",".join(self.config.watch_genes), id="input-watch-genes")
            yield Input(placeholder="DEG checkpoint threshold", value=str(self.config.deg_checkpoint_threshold), id="input-deg-threshold")

        with ScrollableContainer(id="stage-setup"):
            all_tools = get_all_tools()
            for stage in DEFAULT_STAGE_ORDER:
                stage_cfg = self.config.stages.get(stage, StageConfig())
                tools = all_tools.get(stage, {})
                if not tools:
                    continue

                yield Label(f"[bold]{stage.upper()}[/bold]")
                for tool_name, spec in tools.items():
                    cb = Checkbox(spec.description or tool_name, value=tool_name in stage_cfg.tools, id=f"cb-{stage}-{tool_name}")
                    self.tool_checkboxes.append(ToolCheckbox(stage, tool_name, cb))
                    yield cb

        with Container(id="install-progress"):
            yield Label("Installation Progress", id="progress-label")
            yield ProgressBar(total=100, show_eta=False, id="progress-bar")
            yield Static("", id="progress-status")
            yield Button("Install Selected Tools", id="btn-install", variant="primary")
            yield Button("Save Config", id="btn-save", variant="default")

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-install":
            await self._install_tools()
        elif event.button.id == "btn-save":
            self._save_config()

    async def _install_tools(self) -> None:
        self._update_progress(0, "Collecting selected tools...")
        self.query_one("#btn-install", Button).disabled = True

        selected: dict[str, list[str]] = {}
        for tc in self.tool_checkboxes:
            if tc.checkbox.value:
                selected.setdefault(tc.stage, []).append(tc.tool)

        for stage in DEFAULT_STAGE_ORDER:
            stage_cfg = self.config.stages.get(stage, StageConfig())
            stage_cfg.tools = selected.get(stage, [])
            stage_cfg.enabled = len(stage_cfg.tools) > 0
            self.config.stages[stage] = stage_cfg

        self._update_progress(10, "Building environments...")

        def progress_cb(msg: str, current: int, total: int):
            pct = 10 + int((current / max(total, 1)) * 80)
            self._update_progress(pct, msg)

        try:
            await build_all_envs_async(self.config, progress_cb)
            self._update_progress(100, "Installation complete!")
        except Exception as e:
            self._update_progress(0, f"Error: {e}")
        finally:
            self.query_one("#btn-install", Button).disabled = False

    def _update_progress(self, pct: int, msg: str) -> None:
        self.query_one("#progress-bar", ProgressBar).progress = pct
        self.query_one("#progress-status", Static).update(msg)

    def _save_config(self) -> None:
        for tc in self.tool_checkboxes:
            stage_cfg = self.config.stages.get(tc.stage, StageConfig())
            if tc.checkbox.value:
                if tc.tool not in stage_cfg.tools:
                    stage_cfg.tools.append(tc.tool)
            else:
                if tc.tool in stage_cfg.tools:
                    stage_cfg.tools.remove(tc.tool)
            stage_cfg.enabled = len(stage_cfg.tools) > 0
            self.config.stages[tc.stage] = stage_cfg

        self.config.watch_dir = Path(self.query_one("#input-watch-dir", Input).value.strip())
        self.config.output_dir = Path(self.query_one("#input-output-dir", Input).value.strip())
        val = self.query_one("#input-genome-fa", Input).value.strip()
        self.config.genome_fa = Path(val) if val else None
        val = self.query_one("#input-annotation-gtf", Input).value.strip()
        self.config.annotation_gtf = Path(val) if val else None
        val = self.query_one("#input-samplesheet", Input).value.strip()
        self.config.samplesheet = Path(val) if val else None
        self.config.library_chemistry = self.query_one("#select-chemistry", Select).value
        self.config.watch_genes = [g.strip() for g in self.query_one("#input-watch-genes", Input).value.split(",") if g.strip()]
        self.config.deg_checkpoint_threshold = int(self.query_one("#input-deg-threshold", Input).value or "250000")

        save_config(self.config)
        if self.on_config_change:
            self.on_config_change(self.config)
        self.query_one("#progress-status", Static).update("Configuration saved!")