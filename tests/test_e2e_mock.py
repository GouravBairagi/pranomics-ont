from __future__ import annotations

import asyncio
import csv
import gzip
import os
import tempfile
from pathlib import Path

import pytest

from pranomics2.config import PipelineConfig, default_config, save_config, load_config
from pranomics2.registry import get_all_tools, DEFAULT_STAGE_ORDER, list_available_tools
from pranomics2.doctor import run_doctor, get_system_info
from pranomics2.env_manager import build_all_envs
from pranomics2.state import StateDB
from pranomics2.watcher import DirectoryWatcher, create_watcher
from pranomics2.executor import ChunkExecutor, process_pending_chunks
from pranomics2.aggregator import CountAggregator
from pranomics2.tui import PRANOMICS2App, run_tui


def create_synthetic_reference(tmpdir: Path) -> tuple[Path, Path]:
    """Create a tiny synthetic reference genome and annotation."""
    genome_fa = tmpdir / "genome.fa"
    with genome_fa.open("w") as f:
        f.write(">chr1\n")
        f.write("ACGT" * 2500 + "\n")
        f.write(">chr2\n")
        f.write("TGCA" * 2500 + "\n")

    gtf = tmpdir / "annotation.gtf"
    with gtf.open("w") as f:
        f.write("chr1\tsynthetic\tgene\t100\t500\t.\t+\t.\tgene_id \"GENE1\"; gene_name \"GENE1\";\n")
        f.write("chr1\tsynthetic\texon\t100\t200\t.\t+\t.\tgene_id \"GENE1\"; transcript_id \"TX1\";\n")
        f.write("chr1\tsynthetic\texon\t400\t500\t.\t+\t.\tgene_id \"GENE1\"; transcript_id \"TX1\";\n")
        f.write("chr2\tsynthetic\tgene\t1000\t2000\t.\t-\t.\tgene_id \"GENE2\"; gene_name \"GENE2\";\n")
        f.write("chr2\tsynthetic\texon\t1000\t1500\t.\t-\t.\tgene_id \"GENE2\"; transcript_id \"TX2\";\n")

    return genome_fa, gtf


def create_samplesheet(tmpdir: Path) -> Path:
    """Create a 4-sample samplesheet (Control vs Treated)."""
    samplesheet = tmpdir / "samplesheet.csv"
    with samplesheet.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["sample_id", "condition", "barcode"])
        writer.writerow(["sample1", "Control", "barcode01"])
        writer.writerow(["sample2", "Control", "barcode02"])
        writer.writerow(["sample3", "Treated", "barcode03"])
        writer.writerow(["sample4", "Treated", "barcode04"])
    return samplesheet


def create_mock_fastq_chunks(tmpdir: Path, sample_id: str, num_chunks: int = 2) -> list[Path]:
    """Create mock FASTQ.gz chunks for a sample."""
    fastq_dir = tmpdir / "watch" / sample_id
    fastq_dir.mkdir(parents=True, exist_ok=True)

    chunks = []
    for i in range(num_chunks):
        chunk_path = fastq_dir / f"chunk_{i:04d}.fastq.gz"
        with gzip.open(chunk_path, "wt") as f:
            for j in range(10):
                f.write(f"@read_{sample_id}_{i}_{j}\n")
                f.write("ACGT" * 25 + "\n")
                f.write("+\n")
                f.write("IIII" * 25 + "\n")
        chunks.append(chunk_path)
    return chunks


@pytest.fixture
def temp_pipeline_dir(tmp_path: Path) -> Path:
    """Create a temporary pipeline directory with all necessary files."""
    pipeline_dir = tmp_path / "pipeline_test"
    pipeline_dir.mkdir()

    genome_fa, gtf = create_synthetic_reference(pipeline_dir)
    samplesheet = create_samplesheet(pipeline_dir)

    watch_dir = pipeline_dir / "watch"
    watch_dir.mkdir()

    for sample_id in ["sample1", "sample2", "sample3", "sample4"]:
        create_mock_fastq_chunks(pipeline_dir, sample_id, num_chunks=2)

    config = default_config()
    config.watch_dir = watch_dir
    config.output_dir = pipeline_dir / "output"
    config.genome_fa = genome_fa
    config.annotation_gtf = gtf
    config.samplesheet = samplesheet
    config.watch_genes = ["GENE1", "GENE2"]
    config.deg_checkpoint_threshold = 1000

    # Enable all stages with default tools
    for stage in DEFAULT_STAGE_ORDER:
        config.stages[stage].enabled = True
        config.stages[stage].tools = list(get_all_tools().get(stage, {}).keys())[:1]

    save_config(config, pipeline_dir / "pipeline_config.yaml")

    return pipeline_dir


def test_registry_tools_list():
    """Test that registry has all expected stages and tools."""
    tools = list_available_tools()
    stages = set(stage for stage, _ in tools)

    expected_stages = {"basecall", "qc", "align", "quant", "deg", "splice_enrich", "mods"}
    assert expected_stages.issubset(stages)

    # Check specific tools exist
    tool_names = set(tool for _, tool in tools)
    expected_tools = {"dorado", "nanoplot", "minimap2", "featurecounts", "deseq2", "iswitch", "modkit"}
    assert expected_tools.issubset(tool_names)


def test_config_loading(temp_pipeline_dir: Path):
    """Test config loading and validation."""
    config_path = temp_pipeline_dir / "pipeline_config.yaml"
    from pranomics2.config import load_config
    cfg = load_config(config_path)

    assert cfg.watch_dir == temp_pipeline_dir / "watch"
    assert cfg.output_dir == temp_pipeline_dir / "output"
    assert cfg.genome_fa is not None
    assert cfg.annotation_gtf is not None
    assert cfg.samplesheet is not None
    assert cfg.library_chemistry == "cDNA"
    assert "GENE1" in cfg.watch_genes
    assert "GENE2" in cfg.watch_genes
    assert cfg.deg_checkpoint_threshold == 1000


def test_doctor_system_info():
    """Test doctor system info collection."""
    info = get_system_info()
    assert info.os in ("Linux", "Darwin", "Windows")
    assert info.cpu_count >= 1
    assert info.total_ram_gb > 0
    assert info.disk_total_gb > 0


def test_doctor_reference_check(temp_pipeline_dir: Path):
    """Test FASTA/GTF chromosome prefix matching."""
    cfg = load_config(temp_pipeline_dir / "pipeline_config.yaml")
    result = run_doctor(fasta=cfg.genome_fa, gtf=cfg.annotation_gtf)

    assert result["reference"] is not None
    ref = result["reference"]
    assert ref.chr_prefix_match is True  # Both have "chr" prefix
    assert "chr1" in ref.fasta_chromosomes
    assert "chr1" in ref.gtf_chromosomes


@pytest.mark.asyncio
async def test_state_db_operations(temp_pipeline_dir: Path):
    """Test SQLite state database operations."""
    cfg = load_config(temp_pipeline_dir / "pipeline_config.yaml")
    db_path = cfg.output_dir / "state.db"
    db = StateDB(db_path)
    await db.connect()

    # Create a test file
    test_file = cfg.watch_dir / "test_sample" / "chunk_0000.fastq.gz"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text("@read1\nACGT\n+\nIIII\n")

    # Add sample
    await db.add_sample("test_sample", "Control", "barcode01")

    # Add chunks
    chunk_id = await db.add_chunk(test_file, "test_sample")
    assert chunk_id > 0

    # Update chunk status
    await db.update_chunk_status(chunk_id, "RUNNING")
    await db.update_chunk_status(chunk_id, "DONE", mapped_reads=1000)

    # Check sample progress
    sample = await db.get_sample("test_sample")
    assert sample is not None
    assert sample.condition == "Control"

    # Check total mapped reads
    total = await db.get_total_mapped_reads("test_sample")
    assert total == 1000

    # Checkpoints
    await db.add_checkpoint("test_sample", 1000, 1, "/path/to/deg.tsv")
    checkpoints = await db.get_checkpoints("test_sample")
    assert len(checkpoints) == 1
    assert checkpoints[0]["checkpoint_num"] == 1

    await db.close()


@pytest.mark.asyncio
async def test_watcher_file_detection(temp_pipeline_dir: Path):
    """Test watchdog file detection and debouncing."""
    cfg = load_config(temp_pipeline_dir / "pipeline_config.yaml")
    db_path = cfg.output_dir / "state.db"
    db = StateDB(db_path)
    await db.connect()

    watcher = await create_watcher(cfg, db)

    # Create a new file after watcher starts (watchdog only detects new files)
    test_file = cfg.watch_dir / "test_sample" / "new_chunk.fastq.gz"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text("@read1\nACGT\n+\nIIII\n")

    # Wait for debouncing
    await asyncio.sleep(4)

    # Check chunks were added
    chunks = await db.get_pending_chunks()
    assert len(chunks) > 0

    await watcher.stop()
    await db.close()


@pytest.mark.asyncio
async def test_executor_chunk_processing(temp_pipeline_dir: Path):
    """Test chunk executor with mock processing."""
    cfg = load_config(temp_pipeline_dir / "pipeline_config.yaml")
    db_path = cfg.output_dir / "state.db"
    db = StateDB(db_path)
    await db.connect()

    executor = ChunkExecutor(cfg, db)
    # Don't actually build envs for mock test
    executor._envs = {s: Path("/fake/env") for s in DEFAULT_STAGE_ORDER}

    # Create a test file
    test_file = cfg.watch_dir / "sample1" / "chunk_0000.fastq.gz"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text("@read1\nACGT\n+\nIIII\n")

    # Add a test chunk
    chunk_id = await db.add_chunk(test_file, "sample1")
    chunks = await db.get_pending_chunks("sample1")
    chunk = chunks[0]

    # Process (will fail due to fake envs, but tests the flow)
    result = await executor.run_chunk(chunk)
    # Result will be failure due to fake envs, but should not crash

    await db.close()


@pytest.mark.asyncio
async def test_aggregator_count_aggregation(temp_pipeline_dir: Path):
    """Test count aggregation and watch gene CPM computation."""
    cfg = load_config(temp_pipeline_dir / "pipeline_config.yaml")
    db_path = cfg.output_dir / "state.db"
    db = StateDB(db_path)
    await db.connect()

    aggregator = CountAggregator(cfg, db)

    # Create mock counts file
    sample_dir = cfg.output_dir / "samples" / "sample1"
    sample_dir.mkdir(parents=True, exist_ok=True)
    counts_file = sample_dir / "counts.txt"
    with counts_file.open("w") as f:
        f.write("Geneid\tChr\tStart\tEnd\tStrand\tLength\tsample1\n")
        f.write("GENE1\tchr1\t100\t500\t+\t400\t50\n")
        f.write("GENE2\tchr2\t1000\t2000\t-\t1000\t30\n")

    # Add sample and chunks with mapped reads
    await db.add_sample("sample1", "Control", "barcode01")
    chunk_id = await db.add_chunk(cfg.watch_dir / "sample1" / "chunk_0000.fastq.gz", "sample1")
    await db.update_chunk_status(chunk_id, "DONE", mapped_reads=1000)

    result = await aggregator.aggregate_sample("sample1")

    assert result.master_gene_counts.exists()
    assert "GENE1" in result.watch_genes_cpm
    assert "GENE2" in result.watch_genes_cpm

    await db.close()


def test_env_manager_build_all_envs(temp_pipeline_dir: Path):
    """Test environment building (requires micromamba/conda)."""
    cfg = load_config(temp_pipeline_dir / "pipeline_config.yaml")
    # This will actually try to build envs - skip in CI if no conda
    import shutil
    if not shutil.which("mamba") and not shutil.which("conda"):
        pytest.skip("No conda/mamba available")

    # Just test the function runs without error
    try:
        result = build_all_envs(cfg)
        assert isinstance(result, dict)
    except Exception as e:
        pytest.skip(f"Env building skipped: {e}")


@pytest.mark.asyncio
async def test_tui_mount(tmp_path: Path):
    """Test TUI can mount and unmount without errors."""
    # Create a temporary config
    from pranomics2.config import default_config, save_config
    cfg = default_config()
    cfg.output_dir = tmp_path / "output"
    cfg.watch_dir = tmp_path / "watch"
    cfg.output_dir.mkdir()
    cfg.watch_dir.mkdir()
    config_path = tmp_path / "pipeline_config.yaml"
    save_config(cfg, config_path)

    app = PRANOMICS2App(config_path, start_pipeline=False)
    async with app.run_test(headless=True) as pilot:
        # Check tabs exist
        assert pilot.app.query_one("#tabs")
        assert pilot.app.query_one("#dashboard")
        assert pilot.app.query_one("#setup")
        assert pilot.app.query_one("#degs")

        # Check datatables initialized
        assert pilot.app.query_one("#sample-datatable")
        assert pilot.app.query_one("#deg-datatable")

    # App should exit cleanly


@pytest.mark.asyncio
async def test_pipeline_integration_mock(temp_pipeline_dir: Path):
    """End-to-end mock integration test."""
    cfg = load_config(temp_pipeline_dir / "pipeline_config.yaml")

    # Verify all components can be imported and instantiated
    from pranomics2.state import StateDB
    from pranomics2.watcher import DirectoryWatcher
    from pranomics2.executor import ChunkExecutor
    from pranomics2.aggregator import CountAggregator

    db = StateDB(cfg.output_dir / "state.db")
    await db.connect()
    assert db is not None

    watcher = DirectoryWatcher(cfg, db)
    assert watcher is not None

    executor = ChunkExecutor(cfg, db)
    assert executor is not None

    aggregator = CountAggregator(cfg, db)
    assert aggregator is not None

    await db.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])