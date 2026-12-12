from __future__ import annotations

import asyncio
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .config import PipelineConfig, StageConfig
from .registry import ToolSpec, get_all_tools, DEFAULT_STAGE_ORDER


BASE_DIR = Path(os.environ.get("PRANOMICS2_BASE_DIR") or os.environ.get("PRAANOMICS2_BASE_DIR", Path.home() / ".pranomics2"))
ENVS_DIR = BASE_DIR / "envs"
BIN_DIR = BASE_DIR / "bin"
MICROMAMBA_PATH = BIN_DIR / ("micromamba.exe" if platform.system() == "Windows" else "micromamba")
DORADO_PATH = BIN_DIR / ("dorado.exe" if platform.system() == "Windows" else "dorado")


ProgressCallback = Callable[[str, int, int], None]  # (message, current, total)


def detect_conda() -> str | None:
    for cmd in ("mamba", "conda"):
        path = shutil.which(cmd)
        if path:
            return path
    return None


def bootstrap_micromamba(progress: ProgressCallback | None = None) -> Path:
    BIN_DIR.mkdir(parents=True, exist_ok=True)

    if MICROMAMBA_PATH.exists():
        return MICROMAMBA_PATH

    system = platform.system().lower()
    machine = platform.machine().lower()

    if system == "linux":
        if machine in ("x86_64", "amd64"):
            url = "https://micro.mamba.pm/api/micromamba/linux-64/latest"
        elif machine in ("aarch64", "arm64"):
            url = "https://micro.mamba.pm/api/micromamba/linux-aarch64/latest"
        else:
            raise RuntimeError(f"Unsupported architecture: {machine}")
    elif system == "darwin":
        if machine in ("x86_64", "amd64"):
            url = "https://micro.mamba.pm/api/micromamba/osx-64/latest"
        elif machine in ("arm64", "aarch64"):
            url = "https://micro.mamba.pm/api/micromamba/osx-arm64/latest"
        else:
            raise RuntimeError(f"Unsupported architecture: {machine}")
    elif system == "windows":
        url = "https://micro.mamba.pm/api/micromamba/win-64/latest"
    else:
        raise RuntimeError(f"Unsupported OS: {system}")

    archive_path = BIN_DIR / "micromamba.tar.bz2"
    try:
        if progress:
            progress("Downloading micromamba...", 0, 1)
        urllib.request.urlretrieve(url, archive_path)
        if progress:
            progress("Extracting micromamba...", 1, 1)
        subprocess.run(["tar", "-xjf", str(archive_path), "-C", str(BIN_DIR), "bin/micromamba"], check=True)
        extracted = BIN_DIR / "bin" / "micromamba"
        if extracted.exists():
            extracted.rename(MICROMAMBA_PATH)
        shutil.rmtree(BIN_DIR / "bin", ignore_errors=True)
        archive_path.unlink(missing_ok=True)
        MICROMAMBA_PATH.chmod(0o755)
    except Exception as e:
        raise RuntimeError(f"Failed to bootstrap micromamba: {e}") from e

    return MICROMAMBA_PATH


async def bootstrap_micromamba_async(progress: ProgressCallback | None = None) -> Path:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, bootstrap_micromamba, progress)


def get_micromamba() -> Path:
    conda = detect_conda()
    if conda:
        return Path(conda)
    return bootstrap_micromamba()


async def get_micromamba_async(progress: ProgressCallback | None = None) -> Path:
    conda = detect_conda()
    if conda:
        return Path(conda)
    return await bootstrap_micromamba_async(progress)


def micromamba_run(env_path: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    mamba = get_micromamba()
    cmd = [str(mamba), "run", "-p", str(env_path), *args]
    return subprocess.run(cmd, check=check, capture_output=True, text=True)


async def micromamba_run_async(env_path: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    loop = asyncio.get_event_loop()
    import functools
    return await loop.run_in_executor(None, functools.partial(micromamba_run, env_path, *args, check=check))


def create_env(env_path: Path, channels: list[str], packages: list[str], progress: ProgressCallback | None = None) -> None:
    env_path.parent.mkdir(parents=True, exist_ok=True)
    mamba = get_micromamba()

    channel_args = []
    for ch in channels:
        channel_args.extend(["-c", ch])

    cmd = [str(mamba), "create", "-p", str(env_path), *channel_args, *packages, "-y"]
    if progress:
        progress(f"Creating env: {env_path.name}", 0, 1)
    subprocess.run(cmd, check=True)
    if progress:
        progress(f"Created env: {env_path.name}", 1, 1)


async def create_env_async(env_path: Path, channels: list[str], packages: list[str], progress: ProgressCallback | None = None) -> None:
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, create_env, env_path, channels, packages, progress)


def install_pip(env_path: Path, packages: list[str]) -> None:
    if not packages:
        return
    pip_cmd = [str(env_path / "bin" / "pip"), "install", *packages]
    subprocess.run(pip_cmd, check=True)


def download_binary(spec: ToolSpec, env_path: Path, progress: ProgressCallback | None = None) -> Path:
    """Download a binary-only tool (e.g., dorado) to the environment's bin directory."""
    if not spec.download_url or not spec.binary_name:
        raise ValueError(f"No download URL or binary name for {spec.name}")

    bin_dir = env_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    binary_path = bin_dir / spec.binary_name

    if binary_path.exists():
        if progress:
            progress(f"{spec.name} already exists", 1, 1)
        return binary_path

    if progress:
        progress(f"Downloading {spec.name}...", 0, 1)

    import urllib.request
    import tarfile

    # Download to temporary file
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tmp:
        urllib.request.urlretrieve(spec.download_url, tmp.name)

        # Extract the binary
        with tarfile.open(tmp.name, "r:gz") as tar:
            # Find the binary in the archive
            for member in tar.getmembers():
                if member.name.endswith(spec.binary_name) or member.name.endswith(f"/{spec.binary_name}"):
                    tar.extract(member, bin_dir)
                    # Move to bin_dir if extracted in subdirectory
                    extracted = bin_dir / member.name
                    if extracted != binary_path:
                        shutil.move(str(extracted), str(binary_path))
                    break

    # Clean up
    os.unlink(tmp.name)

    # Make executable
    binary_path.chmod(0o755)

    if progress:
        progress(f"Downloaded {spec.name}", 1, 1)

    return binary_path


def env_exists(env_path: Path) -> bool:
    return (env_path / "conda-meta").exists()


def download_dorado(progress: ProgressCallback | None = None) -> Path:
    """Download and extract dorado binary to ~/.pranomics2/bin/dorado"""
    BIN_DIR.mkdir(parents=True, exist_ok=True)

    if DORADO_PATH.exists():
        return DORADO_PATH

    system = platform.system().lower()
    machine = platform.machine().lower()

    if system == "linux" and machine in ("x86_64", "amd64"):
        url = "https://cdn.oxfordnanopore.com/software/analysis/dorado-0.9.0-linux-x64.tar.gz"
    elif system == "darwin" and machine in ("x86_64", "amd64"):
        url = "https://cdn.oxfordnanopore.com/software/analysis/dorado-0.9.0-osx-x64.tar.gz"
    elif system == "darwin" and machine in ("arm64", "aarch64"):
        url = "https://cdn.oxfordnanopore.com/software/analysis/dorado-0.9.0-osx-arm64.tar.gz"
    else:
        raise RuntimeError(f"Dorado not available for {system}/{machine}")

    archive_path = BIN_DIR / "dorado.tar.gz"
    try:
        if progress:
            progress("Downloading dorado...", 0, 1)
        urllib.request.urlretrieve(url, archive_path)
        if progress:
            progress("Extracting dorado...", 1, 1)
        with tarfile.open(archive_path, "r:gz") as tar:
            tar.extractall(BIN_DIR)
        # Find dorado binary in extracted folder
        for root, dirs, files in os.walk(BIN_DIR):
            for f in files:
                if f == "dorado" or f == "dorado.exe":
                    src = Path(root) / f
                    src.rename(DORADO_PATH)
                    DORADO_PATH.chmod(0o755)
                    break
        shutil.rmtree(BIN_DIR / "dorado", ignore_errors=True)
        archive_path.unlink(missing_ok=True)
    except Exception as e:
        raise RuntimeError(f"Failed to download dorado: {e}") from e

    return DORADO_PATH


async def download_dorado_async(progress: ProgressCallback | None = None) -> Path:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, download_dorado, progress)


def build_stage_env(stage: str, stage_cfg: StageConfig, config: PipelineConfig, progress: ProgressCallback | None = None) -> Path:
    env_name = stage_cfg.env_name or f"pranomics2-{stage}"
    env_path = ENVS_DIR / env_name

    if env_exists(env_path):
        return env_path

    all_tools = get_all_tools()
    stage_tools = all_tools.get(stage, {})

    selected_tools = list(stage_cfg.tools) if stage_cfg.tools else []

    channels: set[str] = set()
    packages: list[str] = []
    pip_packages: list[str] = []
    binary_tools: list[ToolSpec] = []

    for tool_name in selected_tools:
        spec = stage_tools.get(tool_name)
        if not spec:
            continue
        channels.update(spec.conda_channels)
        packages.extend(spec.conda_packages)
        pip_packages.extend(spec.pip_packages)
        if spec.is_binary_download:
            binary_tools.append(spec)

    # Create conda env only if there are conda/pip packages
    if packages or pip_packages:
        create_env(env_path, sorted(channels), packages, progress)
        if pip_packages:
            install_pip(env_path, pip_packages)
    else:
        # Ensure env parent directory exists even if no packages
        env_path.parent.mkdir(parents=True, exist_ok=True)

    # Download binary-only tools (e.g., dorado)
    for spec in binary_tools:
        if spec.download_url and spec.binary_name:
            if progress:
                progress(f"Downloading {spec.name}...", 0, 1)
            download_binary(spec, env_path, progress)

    return env_path


async def build_stage_env_async(stage: str, stage_cfg: StageConfig, config: PipelineConfig, progress: ProgressCallback | None = None) -> Path:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, build_stage_env, stage, stage_cfg, config, progress)


def build_all_envs(config: PipelineConfig, progress: ProgressCallback | None = None) -> dict[str, Path]:
    results: dict[str, Path] = {}
    for stage in DEFAULT_STAGE_ORDER:
        stage_cfg = config.stages.get(stage, StageConfig())
        if stage_cfg.enabled:
            results[stage] = build_stage_env(stage, stage_cfg, config, progress)
    return results


async def build_all_envs_async(config: PipelineConfig, progress: ProgressCallback | None = None) -> dict[str, Path]:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, build_all_envs, config, progress)


def list_envs() -> list[Path]:
    if not ENVS_DIR.exists():
        return []
    return [p for p in ENVS_DIR.iterdir() if p.is_dir() and (p / "conda-meta").exists()]


def remove_env(env_name: str) -> bool:
    env_path = ENVS_DIR / env_name
    if env_path.exists():
        shutil.rmtree(env_path)
        return True
    return False


def get_env_bin_path(env_path: Path, binary: str) -> Path | None:
    bin_path = env_path / "bin" / binary
    if bin_path.exists():
        return bin_path
    if platform.system() == "Windows":
        bin_path = env_path / "Scripts" / f"{binary}.exe"
        if bin_path.exists():
            return bin_path
    return None