from __future__ import annotations

import asyncio
import psutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.widgets import (
    Button, DataTable, Footer, Header, Label, Log, ProgressBar, Static, TabbedContent, TabPane, Input
)
from textual.events import Key

from pranomics2.config import PipelineConfig, load_config, save_config, default_config
from pranomics2.registry import get_all_tools, DEFAULT_STAGE_ORDER, list_available_tools
from pranomics2.doctor import run_doctor, SystemInfo
from pranomics2.env_manager import build_all_envs_async
from pranomics2.state import StateDB
from pranomics2.watcher import create_watcher, DirectoryWatcher
from pranomics2.executor import ChunkExecutor, process_pending_chunks
from pranomics2.aggregator import CountAggregator, run_r_deg_checkpoint
from pranomics2.tui.setup_screen import SetupScreen


@dataclass
class PipelineState:
    config: PipelineConfig
    state_db: StateDB | None = None
    watcher: DirectoryWatcher | None = None
    executor: ChunkExecutor | None = None
    aggregator: CountAggregator | None = None
    running: bool = False
    paused: bool = False
    current_sample: str = ""


class PRANOMICS2App(App):
    TITLE = "PRANOMICS-2"
    CSS_PATH = "styles.tcss"
    BINDINGS = [
        Binding("1", "switch_tab('dashboard')", "Dashboard"),
        Binding("2", "switch_tab('setup')", "Setup"),
        Binding("3", "switch_tab('degs')", "DEGs"),
        Binding("d", "run_doctor", "Doctor"),
        Binding("f", "force_deg", "Force DEG"),
        Binding("p", "toggle_pause", "Pause/Resume"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, config_path: Path | None = None, start_pipeline: bool = True):
        super().__init__()
        self.config = load_config(config_path)
        self.pipeline = PipelineState(config=self.config)
        self._update_task: asyncio.Task | None = None
        self._start_pipeline_on_mount = start_pipeline

    def compose(self) -> ComposeResult:
        yield Header(id="header")
        with TabbedContent(id="tabs"):
            with TabPane("Dashboard", id="dashboard"):
                yield from self._compose_dashboard()
            with TabPane("Setup", id="setup"):
                yield SetupScreen(self.config, on_config_change=self._on_config_change)
            with TabPane("DEGs", id="degs"):
                yield from self._compose_deg_screen()
        yield Footer()

    def _compose_dashboard(self) -> ComposeResult:
        with Container(id="dashboard-content"):
            with Horizontal(id="dashboard-top"):
                with Vertical(id="dashboard-left"):
                    yield Label("Run Information", id="run-info-title")
                    yield Static("", id="run-info")
                    yield Label("System Telemetry", id="telemetry-title")
                    yield Static("", id="telemetry")
                with Vertical(id="dashboard-right"):
                    yield Label("Stage Progress", id="stage-title")
                    with ScrollableContainer(id="stage-progress"):
                        yield Static("", id="stage-matrix")
            with Horizontal(id="dashboard-bottom"):
                with ScrollableContainer(id="sample-table"):
                    yield DataTable(id="sample-datatable")
                with ScrollableContainer(id="deg-summary"):
                    yield Static("", id="deg-summary-content")
            with Container(id="log-panel"):
                yield Log(id="main-log", highlight=True)

    def _compose_deg_screen(self) -> ComposeResult:
        with Container(id="deg-screen"):
            yield DataTable(id="deg-datatable")
            with Horizontal(id="deg-controls"):
                yield Button("Refresh", id="btn-deg-refresh", variant="primary")
                yield Button("Export TSV", id="btn-deg-export", variant="default")

    async def on_mount(self) -> None:
        self._init_datatables()
        if self._start_pipeline_on_mount:
            try:
                await self._start_pipeline()
                self._update_task = asyncio.create_task(self._periodic_update())
            except Exception as e:
                await self._log_message(f"Pipeline startup failed: {e}")

    async def on_unmount(self) -> None:
        if self._update_task:
            self._update_task.cancel()
        try:
            await self._stop_pipeline()
        except Exception:
            pass

    def _init_datatables(self) -> None:
        sample_table = self.query_one("#sample-datatable", DataTable)
        sample_table.add_columns("Sample", "Condition", "Barcode", "Chunks", "Done", "Mapped Reads", "Status")
        sample_table.cursor_type = "row"
        sample_table.show_header = True
        # Show initial empty state
        sample_table.add_row("—", "Waiting for data...", "—", "—", "—", "—", "—")

        deg_table = self.query_one("#deg-datatable", DataTable)
        deg_table.add_columns("Gene ID", "baseMean", "log2FC", "p-value", "padj", "Significant")
        deg_table.cursor_type = "row"
        deg_table.show_header = True
        deg_table.add_row("—", "Run analysis to generate DEG results", "—", "—", "—", "—")

    async def _start_pipeline(self) -> None:
        await self._log_message(f"[bold cyan]Starting PRANOMICS-2 pipeline[/bold cyan]")
        await self._log_message(f"Watch dir: {self.config.watch_dir}")
        await self._log_message(f"Output dir: {self.config.output_dir}")

        self.pipeline.state_db = StateDB(self.config.output_dir / "state.db")
        await self.pipeline.state_db.connect()

        self.pipeline.executor = ChunkExecutor(self.config, self.pipeline.state_db, self._log_message)
        try:
            await self.pipeline.executor.ensure_envs()
        except Exception as e:
            await self._log_message(f"[yellow]Environment build failed: {e}[/yellow]")

        self.pipeline.aggregator = CountAggregator(self.config, self.pipeline.state_db, self._log_message)

        self.pipeline.watcher = await create_watcher(self.config, self.pipeline.state_db)
        await self._log_message(f"[green]Watcher started — monitoring {self.config.watch_dir} for FASTQ/POD5/BAM files[/green]")

        self.pipeline.running = True
        await self._log_message("[bold green]Pipeline running[/bold green] — Press [P] to pause, [F] to force DEG, [Q] to quit")

    async def _stop_pipeline(self) -> None:
        self.pipeline.running = False
        if self.pipeline.watcher:
            await self.pipeline.watcher.stop()
        if self.pipeline.state_db:
            await self.pipeline.state_db.close()
        await self._log_message("Pipeline stopped")

    async def _periodic_update(self) -> None:
        while self.pipeline.running:
            try:
                await self._update_dashboard()
                await self._process_pipeline()
                await asyncio.sleep(2)
            except asyncio.CancelledError:
                break
            except Exception as e:
                await self._log_message(f"Update error: {e}")

    async def _process_pipeline(self) -> None:
        if self.pipeline.paused or not self.pipeline.executor:
            return

        results = await process_pending_chunks(
            self.config, self.pipeline.state_db, self.pipeline.executor, max_concurrent=1
        )

        for result in results:
            if result.success:
                samples = await self.pipeline.state_db.get_all_samples()
                for sample in samples:
                    await self.pipeline.aggregator.aggregate_sample(sample.sample_id)

    async def _update_dashboard(self) -> None:
        self._update_run_info()
        self._update_telemetry()
        self._update_stage_matrix()
        await self._update_sample_table()
        await self._update_deg_summary()

    def _update_run_info(self) -> None:
        info = self.query_one("#run-info", Static)
        status = "PAUSED" if self.pipeline.paused else "RUNNING"
        info.update(f"""
[bold]Pipeline:[/bold] {self.config.name}
[bold]Status:[/bold] {status}
[bold]Watch Dir:[/bold] {self.config.watch_dir}
[bold]Output Dir:[/bold] {self.config.output_dir}
[bold]Genome:[/bold] {self.config.genome_fa or 'Not set'}
[bold]GTF:[/bold] {self.config.annotation_gtf or 'Not set'}
[bold]Chemistry:[/bold] {self.config.library_chemistry}
[bold]DEG Threshold:[/bold] {self.config.deg_checkpoint_threshold:,} mapped reads
        """.strip())

    def _update_telemetry(self) -> None:
        telemetry = self.query_one("#telemetry", Static)
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        telemetry.update(f"""
[bold]CPU:[/bold] {cpu:.1f}%
[bold]RAM:[/bold] {mem.percent:.1f}% ({mem.available / 1e9:.1f} / {mem.total / 1e9:.1f} GB)
[bold]Disk:[/bold] {disk.percent:.1f}% ({disk.free / 1e9:.1f} / {disk.total / 1e9:.1f} GB free)
        """.strip())

    def _update_stage_matrix(self) -> None:
        matrix = self.query_one("#stage-matrix", Static)
        lines = []
        all_tools = get_all_tools()
        for stage in DEFAULT_STAGE_ORDER:
            stage_cfg = self.config.stages.get(stage)
            if not stage_cfg:
                continue
            tools = ", ".join(stage_cfg.tools) if stage_cfg.tools else "none"
            status = "[green]●[/green]" if stage_cfg.enabled and stage_cfg.tools else "[red]○[/red]"
            lines.append(f"{status} [bold]{stage}[/bold]: {tools}")
        matrix.update("\n".join(lines))

    async def _update_sample_table(self) -> None:
        table = self.query_one("#sample-datatable", DataTable)
        samples = await self.pipeline.state_db.get_all_samples()

        table.clear()
        if not samples:
            table.add_row("—", "No samples detected. Add FASTQ/POD5 files to watch dir.", "—", "—", "—", "—", "—")
            return
        for sample in samples:
            status = "Done" if sample.completed_chunks >= sample.total_chunks and sample.total_chunks > 0 else "Running"
            table.add_row(
                sample.sample_id,
                sample.condition,
                sample.barcode or "-",
                str(sample.total_chunks),
                str(sample.completed_chunks),
                f"{sample.total_mapped_reads:,}",
                status,
            )

    async def _update_deg_summary(self) -> None:
        summary = self.query_one("#deg-summary-content", Static)
        samples = await self.pipeline.state_db.get_all_samples()

        lines = ["[bold]DEG Watchlist & Summary[/bold]"]
        if not samples or all(s.total_mapped_reads == 0 for s in samples):
            lines.append("[dim]No mapped reads yet. Waiting for alignment to complete...[/dim]")
            if self.config.watch_genes:
                lines.append(f"\n[bold]Watch genes:[/bold] {', '.join(self.config.watch_genes)}")
        else:
            for sample in samples:
                if sample.total_mapped_reads > 0:
                    stability = await self.pipeline.aggregator.compute_deg_rank_stability(sample.sample_id)
                    saturation = await self.pipeline.aggregator.compute_gene_saturation(sample.sample_id)
                    lines.append(f"[cyan]{sample.sample_id}[/cyan]: {sample.total_mapped_reads:,} mapped | Stability: {stability:.2f} | Saturation: {saturation:.2f}")

                    if self.config.watch_genes:
                        agg = CountAggregator(self.config, self.pipeline.state_db)
                        watch_cpm = await agg._compute_watch_cpm({}, sample.total_mapped_reads)
                        for gene, cpm in watch_cpm.items():
                            lines.append(f"  {gene}: {cpm:.2f} CPM")

        summary.update("\n".join(lines))

    async def _update_deg_table(self) -> None:
        table = self.query_one("#deg-datatable", DataTable)
        table.clear()

        try:
            master_counts = self.config.output_dir / "master_gene_counts.tsv"
            if master_counts.exists():
                import pandas as pd
                df = pd.read_csv(master_counts, sep="\t", index_col=0)
                if len(df.columns) >= 2:
                    from pranomics2.aggregator import run_r_deg_checkpoint
                    deg_file = await run_r_deg_checkpoint(
                        self.config, "merged", master_counts, self.config.samplesheet or Path("samplesheet.csv"),
                        "deseq2", self.config.output_dir / "deg_checkpoints" / "merged", self._log_message
                    )
                    if deg_file and deg_file.exists():
                        deg_df = pd.read_csv(deg_file, sep="\t")
                        for _, row in deg_df.head(100).iterrows():
                            table.add_row(
                                str(row.get("gene_id", "")),
                                f"{row.get('baseMean', 0):.1f}",
                                f"{row.get('log2FoldChange', 0):.2f}",
                                f"{row.get('pvalue', 1):.2e}",
                                f"{row.get('padj', 1):.2e}",
                                "✓" if row.get('padj', 1) < 0.05 else "✗"
                            )
        except Exception as e:
            await self._log_message(f"DEG table update error: {e}")

    async def _log_message(self, msg: str) -> None:
        try:
            log = self.query_one("#main-log", Log)
            log.write_line(f"[dim]{asyncio.get_event_loop().time():.1f}[/dim] {msg}")
        except Exception:
            pass  # Widget not available (e.g., during testing)

    def _on_config_change(self, config: PipelineConfig) -> None:
        self.config = config
        self._update_run_info()

    def action_switch_tab(self, tab_id: str) -> None:
        tabs = self.query_one("#tabs", TabbedContent)
        tabs.active = tab_id

    def action_run_doctor(self) -> None:
        asyncio.create_task(self._run_doctor_async())

    async def _run_doctor_async(self) -> None:
        await self._log_message("Running doctor diagnostics...")
        result = run_doctor(
            fasta=self.config.genome_fa,
            gtf=self.config.annotation_gtf,
            selected={s: self.config.stages.get(s, {}).tools for s in DEFAULT_STAGE_ORDER},
            env_root=Path.home() / ".pranomics2" / "envs",
        )
        sys_info: SystemInfo = result["system"]
        await self._log_message(f"OS: {sys_info.os} {sys_info.arch}, Python: {sys_info.python_version}")
        await self._log_message(f"CPU: {sys_info.cpu_count} cores, RAM: {sys_info.available_ram_gb:.1f}/{sys_info.total_ram_gb:.1f} GB")
        await self._log_message(f"Disk: {sys_info.disk_free_gb:.1f}/{sys_info.disk_total_gb:.1f} GB free")
        for w in sys_info.warnings:
            await self._log_message(f"[yellow]WARNING: {w}[/yellow]")
        if result["reference"]:
            ref = result["reference"]
            await self._log_message(f"FASTA/GTF prefix match: {'OK' if ref.chr_prefix_match else 'MISMATCH'}")
            for e in ref.errors:
                await self._log_message(f"[red]{e}[/red]")
        for env in result["environments"]:
            status = "OK" if env.found else "MISSING"
            await self._log_message(f"  {env.stage}/{env.tool}: {status}")

    def action_force_deg(self) -> None:
        asyncio.create_task(self._force_deg_async())

    async def _force_deg_async(self) -> None:
        await self._log_message("Forcing DEG checkpoint...")
        samples = await self.pipeline.state_db.get_all_samples()
        for sample in samples:
            await self.pipeline.aggregator.aggregate_sample(sample.sample_id)
        await self._update_deg_table()

    def action_toggle_pause(self) -> None:
        self.pipeline.paused = not self.pipeline.paused
        if self.pipeline.watcher:
            if self.pipeline.paused:
                self.pipeline.watcher.pause()
            else:
                self.pipeline.watcher.resume()
        status = "PAUSED" if self.pipeline.paused else "RESUMED"
        asyncio.create_task(self._log_message(f"Pipeline {status}"))

    def action_quit(self) -> None:
        self.exit()


async def run_tui(config_path: Path | None = None, start_pipeline: bool = False) -> None:
    app = PRANOMICS2App(config_path, start_pipeline=start_pipeline)
    await app.run_async()