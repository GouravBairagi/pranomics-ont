from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Optional

from rich.console import Console
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.panel import Panel

console = Console()


@dataclass
class SubmitConfig:
    scheduler: str = "slurm"  # slurm, pbs, lsf, local
    partition: str = "gpu"
    time: str = "24:00:00"
    nodes: int = 1
    cpus_per_task: int = 8
    memory: str = "64G"
    gpus: int = 1
    account: str = ""
    qos: str = ""
    extra_args: str = ""
    job_name: str = "pranomics2"
    output_dir: str = "slurm_out"
    modules: list[str] = field(default_factory=list)
    conda_env: str = "pranomics2"
    pre_commands: list[str] = field(default_factory=list)
    post_commands: list[str] = field(default_factory=list)


SLURM_TEMPLATE = """#!/bin/bash
#SBATCH --job-name={{job_name}}
#SBATCH --partition={{partition}}
#SBATCH --time={{time}}
#SBATCH --nodes={{nodes}}
#SBATCH --cpus-per-task={{cpus_per_task}}
#SBATCH --mem={{memory}}
{% if gpus > 0 %}#SBATCH --gres=gpu:{{gpus}}
{% endif %}{% if account %}#SBATCH --account={{account}}
{% endif %}{% if qos %}#SBATCH --qos={{qos}}
{% endif %}{% if extra_args %}#SBATCH {{extra_args}}
{% endif %}#SBATCH --output={{output_dir}}/{{job_name}}_%j.out
#SBATCH --error={{output_dir}}/{{job_name}}_%j.err

set -euo pipefail

echo "Job started on $(hostname) at $(date)"
echo "SLURM_JOB_ID: $SLURM_JOB_ID"
echo "SLURM_NODELIST: $SLURM_NODELIST"

{% for module in modules %}
module load {{module}}
{% endfor %}

# Activate conda
source $(conda info --base)/etc/profile.d/conda.sh
conda activate {{conda_env}}

{% for cmd in pre_commands %}
{{cmd}}
{% endfor %}

# Run pranomics2
cd {{work_dir}}
pranomics2 run --config {{config_file}}

{% for cmd in post_commands %}
{{cmd}}
{% endfor %}

echo "Job finished at $(date)"
"""

PBS_TEMPLATE = """#!/bin/bash
#PBS -N {{job_name}}
#PBS -l select={{nodes}}:ncpus={{cpus_per_task}}:mem={{memory}}{% if gpus > 0 %}:ngpus={{gpus}}{% endif %}
#PBS -l walltime={{time}}
{% if account %}#PBS -A {{account}}
{% endif %}{% if qos %}#PBS -q {{qos}}
{% endif %}{% if extra_args %}#PBS {{extra_args}}
{% endif %}#PBS -o {{output_dir}}/{{job_name}}_$PBS_JOBID.out
#PBS -e {{output_dir}}/{{job_name}}_$PBS_JOBID.err

set -euo pipefail

echo "Job started on $(hostname) at $(date)"
echo "PBS_JOBID: $PBS_JOBID"

{% for module in modules %}
module load {{module}}
{% endfor %}

source $(conda info --base)/etc/profile.d/conda.sh
conda activate {{conda_env}}

{% for cmd in pre_commands %}
{{cmd}}
{% endfor %}

cd {{work_dir}}
pranomics2 run --config {{config_file}}

{% for cmd in post_commands %}
{{cmd}}
{% endfor %}

echo "Job finished at $(date)"
"""

LOCAL_TEMPLATE = """#!/bin/bash
# Local execution script
set -euo pipefail

echo "Running locally at $(date)"

{% for cmd in pre_commands %}
{{cmd}}
{% endfor %}

cd {{work_dir}}
pranomics2 run --config {{config_file}}

{% for cmd in post_commands %}
{{cmd}}
{% endfor %}

echo "Finished at $(date)"
"""


def generate_submit_script(config: SubmitConfig, work_dir: Path, config_file: Path) -> str:
    """Generate submission script based on scheduler."""
    templates = {
        "slurm": SLURM_TEMPLATE,
        "pbs": PBS_TEMPLATE,
        "local": LOCAL_TEMPLATE,
    }

    template = templates.get(config.scheduler, SLURM_TEMPLATE)

    # Handle conditionals FIRST (before general replacements)
    result = template

    # GPU conditional
    if config.gpus > 0:
        result = result.replace("{% if gpus > 0 %}#SBATCH --gres=gpu:{{gpus}}\n{% endif %}",
                                f"#SBATCH --gres=gpu:{config.gpus}\n")
    else:
        result = result.replace("{% if gpus > 0 %}#SBATCH --gres=gpu:{{gpus}}\n{% endif %}", "")

    # Account conditional
    if config.account:
        result = result.replace("{% if account %}#SBATCH --account={{account}}\n{% endif %}",
                                f"#SBATCH --account={config.account}\n")
        result = result.replace("{% if account %}#PBS -A {{account}}\n{% endif %}",
                                f"#PBS -A {config.account}\n")
    else:
        result = result.replace("{% if account %}#SBATCH --account={{account}}\n{% endif %}", "")
        result = result.replace("{% if account %}#PBS -A {{account}}\n{% endif %}", "")

    # QoS conditional
    if config.qos:
        result = result.replace("{% if qos %}#SBATCH --qos={{qos}}\n{% endif %}",
                                f"#SBATCH --qos={config.qos}\n")
        result = result.replace("{% if qos %}#PBS -q {{qos}}\n{% endif %}",
                                f"#PBS -q {config.qos}\n")
    else:
        result = result.replace("{% if qos %}#SBATCH --qos={{qos}}\n{% endif %}", "")
        result = result.replace("{% if qos %}#PBS -q {{qos}}\n{% endif %}", "")

    # Extra args conditional
    if config.extra_args:
        result = result.replace("{% if extra_args %}#SBATCH {{extra_args}}\n{% endif %}",
                                f"#SBATCH {config.extra_args}\n")
        result = result.replace("{% if extra_args %}#PBS {{extra_args}}\n{% endif %}",
                                f"#PBS {config.extra_args}\n")
    else:
        result = result.replace("{% if extra_args %}#SBATCH {{extra_args}}\n{% endif %}", "")
        result = result.replace("{% if extra_args %}#PBS {{extra_args}}\n{% endif %}", "")

    # Now handle the simple replacements
    replacements = {
        "{{job_name}}": config.job_name,
        "{{partition}}": config.partition,
        "{{time}}": config.time,
        "{{nodes}}": str(config.nodes),
        "{{cpus_per_task}}": str(config.cpus_per_task),
        "{{memory}}": config.memory,
        "{{gpus}}": str(config.gpus),
        "{{account}}": config.account or "",
        "{{qos}}": config.qos or "",
        "{{extra_args}}": config.extra_args or "",
        "{{output_dir}}": config.output_dir,
        "{{modules}}": "\n".join(f"module load {m}" for m in config.modules),
        "{{conda_env}}": config.conda_env,
        "{{pre_commands}}": "\n".join(config.pre_commands),
        "{{post_commands}}": "\n".join(config.post_commands),
        "{{work_dir}}": str(work_dir),
        "{{config_file}}": str(config_file),
    }

    result = template
    for key, value in replacements.items():
        result = result.replace(key, value)

    # Handle loops
    result = result.replace("{% for module in modules %}\nmodule load {{module}}\n{% endfor %}",
                            "\n".join(f"module load {m}" for m in config.modules))
    result = result.replace("{% for cmd in pre_commands %}\n{{cmd}}\n{% endfor %}",
                            "\n".join(config.pre_commands))
    result = result.replace("{% for cmd in post_commands %}\n{{cmd}}\n{% endfor %}",
                            "\n".join(config.post_commands))

    # Clean up any remaining conditionals that weren't replaced
    result = result.replace("{% if gpus > 0 %}#SBATCH --gres=gpu:{{gpus}}\n{% endif %}", "")
    result = result.replace("{% if account %}#SBATCH --account={{account}}\n{% endif %}", "")
    result = result.replace("{% if qos %}#SBATCH --qos={{qos}}\n{% endif %}", "")
    result = result.replace("{% if extra_args %}#SBATCH {{extra_args}}\n{% endif %}", "")
    result = result.replace("{% if account %}#PBS -A {{account}}\n{% endif %}", "")
    result = result.replace("{% if qos %}#PBS -q {{qos}}\n{% endif %}", "")
    result = result.replace("{% if extra_args %}#PBS {{extra_args}}\n{% endif %}", "")
    result = result.replace("{% if account %}#PBS -A {{account}}\n{% endif %}", "")
    result = result.replace("{% if qos %}#PBS -q {{qos}}\n{% endif %}", "")
    result = result.replace("{% if extra_args %}#PBS {{extra_args}}\n{% endif %}", "")

    # Clean up loops
    result = result.replace("{% for module in modules %}\nmodule load {{module}}\n{% endfor %}", "")
    result = result.replace("{% for cmd in pre_commands %}\n{{cmd}}\n{% endfor %}", "")
    result = result.replace("{% for cmd in post_commands %}\n{{cmd}}\n{% endfor %}", "")

    return result


def submit_job(config: SubmitConfig, work_dir: Path, config_file: Path, dry_run: bool = False) -> Optional[str]:
    """Submit job to scheduler."""
    script = generate_submit_script(config, work_dir, config_file)

    if dry_run:
        console.print(Panel(script, title=f"[bold]{config.scheduler.upper()} Script[/bold]", border_style="cyan"))
        return None

    # Write script
    script_path = work_dir / "submit" / f"{config.job_name}.sh"
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_path.write_text(script)
    script_path.chmod(0o755)

    console.print(f"[green]Script written to {script_path}[/green]")

    # Submit
    if config.scheduler == "slurm":
        result = subprocess.run(["sbatch", str(script_path)], capture_output=True, text=True)
    elif config.scheduler == "pbs":
        result = subprocess.run(["qsub", str(script_path)], capture_output=True, text=True)
    elif config.scheduler == "local":
        result = subprocess.run(["bash", str(script_path)], capture_output=True, text=True)
    else:
        console.print(f"[red]Unknown scheduler: {config.scheduler}[/red]")
        return None

    if result.returncode == 0:
        job_id = result.stdout.strip()
        console.print(f"[green]Job submitted: {job_id}[/green]")
        return job_id
    else:
        console.print(f"[red]Submission failed: {result.stderr}[/red]")
        return None


def interactive_submit_config() -> SubmitConfig:
    """Interactive wizard for submit config."""
    console.print(Panel.fit("[bold cyan]Job Submission Config[/bold cyan]", border_style="cyan"))

    config = SubmitConfig()

    config.scheduler = Prompt.ask("Scheduler", choices=["slurm", "pbs", "local"], default="slurm")

    if config.scheduler != "local":
        config.partition = Prompt.ask("Partition/Queue", default=config.partition)
        config.time = Prompt.ask("Walltime (HH:MM:SS)", default=config.time)
        config.nodes = IntPrompt.ask("Nodes", default=config.nodes)
        config.cpus_per_task = IntPrompt.ask("CPUs per task", default=config.cpus_per_task)
        config.memory = Prompt.ask("Memory (e.g., 64G)", default=config.memory)
        config.gpus = IntPrompt.ask("GPUs", default=config.gpus)
        config.account = Prompt.ask("Account (optional)", default=config.account)
        config.qos = Prompt.ask("QoS (optional)", default=config.qos)
        config.extra_args = Prompt.ask("Extra scheduler args (optional)", default=config.extra_args)

    config.job_name = Prompt.ask("Job name", default=config.job_name)
    config.output_dir = Prompt.ask("Output dir for logs", default=config.output_dir)
    config.modules = Prompt.ask("Modules to load (space-separated)", default="").split()
    config.conda_env = Prompt.ask("Conda env name", default=config.conda_env)

    return config


def submit_workflow(
    config_file: Path,
    scheduler: str = "slurm",
    partition: str = "gpu",
    time: str = "24:00:00",
    cpus: int = 8,
    memory: str = "64G",
    gpus: int = 1,
    dry_run: bool = False,
) -> Optional[str]:
    """Quick submit with common parameters."""
    work_dir = config_file.parent
    config = SubmitConfig(
        scheduler=scheduler,
        partition=partition,
        time=time,
        cpus_per_task=cpus,
        memory=memory,
        gpus=gpus,
    )
    return submit_job(config, work_dir, config_file, dry_run=dry_run)


def generate_nextflow_config(config_file: Path, work_dir: Path) -> str:
    """Generate Nextflow config for pipeline execution."""
    return f"""
params.config = "{config_file}"
workDir = "{work_dir}/nextflow_work"

process {{
    executor = 'slurm'
    queue = 'gpu'
    cpus = 8
    memory = '64 GB'
    gpus = 1
    time = '24h'
}}

profiles {{
    slurm {{
        process.executor = 'slurm'
    }}
    local {{
        process.executor = 'local'
    }}
}}

singularity.enabled = false
conda.enabled = true
"""


def generate_snakemake_config(config_file: Path, work_dir: Path) -> str:
    """Generate Snakemake config."""
    return f"""
configfile: "{config_file}"

workdir: "{work_dir}"

cores: 8
resources:
    mem_mb = 65536
    gpu = 1

cluster: "sbatch --partition=gpu --time=24:00:00 --cpus-per-task={{threads}} --mem={{resources.mem_mb}}M --gres=gpu:{{resources.gpu}} --output=slurm_out/snakemake_%j.out --error=slurm_out/snakemake_%j.err"

cluster-status: "snakemake-slurm-status"
cluster-cancel: "scancel"
max-jobs-per-second: 5
max-status-checks-per-second: 1
"""


def create_submit_scripts(config_file: Path, work_dir: Path) -> dict[str, Path]:
    """Create all submission scripts."""
    scripts_dir = work_dir / "submit"
    scripts_dir.mkdir(parents=True, exist_ok=True)

    configs = {
        "slurm": SubmitConfig(scheduler="slurm"),
        "pbs": SubmitConfig(scheduler="pbs"),
        "local": SubmitConfig(scheduler="local"),
    }

    paths = {}
    for name, config in configs.items():
        script = generate_submit_script(config, work_dir, config_file)
        path = scripts_dir / f"{name}.sh"
        path.write_text(script)
        path.chmod(0o755)
        paths[name] = path

    console.print(f"[green]Created submission scripts in {scripts_dir}[/green]")
    for name, path in paths.items():
        console.print(f"  {name}: {path}")

    return paths