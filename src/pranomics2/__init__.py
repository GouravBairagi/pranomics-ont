from __future__ import annotations

__version__ = "0.1.1"

from .config import PipelineConfig, StageConfig, load_config, save_config, default_config
from .registry import ToolSpec, get_stage_tools, get_all_tools, list_available_tools, DEFAULT_STAGE_ORDER
from .doctor import SystemInfo, RefCheck, EnvCheck, get_system_info, check_fasta_gtf_match, run_doctor
from .env_manager import build_stage_env, build_all_envs, list_envs, remove_env, get_micromamba
from .state import StateDB, ChunkRecord, SampleRecord
from .watcher import DirectoryWatcher, create_watcher
from .executor import ChunkExecutor, ChunkResult, process_pending_chunks
from .aggregator import CountAggregator, AggregationResult, run_r_deg_checkpoint, run_r_isoform_checkpoint
from .tui import PRANOMICS2App, run_tui
from .wizard import run_wizard
from .report import generate_report, ReportGenerator
from .presets import PresetPipeline, list_presets, recommend_preset, get_preset, apply_preset

__all__ = [
    "__version__",
    "PipelineConfig",
    "StageConfig",
    "load_config",
    "save_config",
    "default_config",
    "ToolSpec",
    "get_stage_tools",
    "get_all_tools",
    "list_available_tools",
    "DEFAULT_STAGE_ORDER",
    "SystemInfo",
    "RefCheck",
    "EnvCheck",
    "get_system_info",
    "check_fasta_gtf_match",
    "run_doctor",
    "build_stage_env",
    "build_all_envs",
    "list_envs",
    "remove_env",
    "get_micromamba",
    "StateDB",
    "ChunkRecord",
    "SampleRecord",
    "DirectoryWatcher",
    "create_watcher",
    "ChunkExecutor",
    "ChunkResult",
    "process_pending_chunks",
    "CountAggregator",
    "AggregationResult",
    "run_r_deg_checkpoint",
    "run_r_isoform_checkpoint",
    "PRANOMICS2App",
    "run_tui",
    "run_wizard",
    "generate_report",
    "ReportGenerator",
    "PresetPipeline",
    "list_presets",
    "recommend_preset",
    "get_preset",
    "apply_preset",
]