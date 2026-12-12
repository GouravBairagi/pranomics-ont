# PRANOMICS-2

**Simple · Automated · Reproducible** ONT RNA-seq Analysis Pipeline

```bash
pip install pranomics-ont
pranomics2
```

That's it. Put your FASTQ files in `~/pranomics2_data/data/`, run `pranomics2`, pick a number.

---

## Quick Start

```bash
# 1. Install
pip install pranomics-ont

# 2. Initialize (creates folders, downloads reference genomes)
pranomics2 init

# 3. Add your data
# Put FASTQ files in: ~/pranomics2_data/data/sample1/reads.fastq.gz

# 4. Run
pranomics2
```

---

## What It Does

| Step | Tool | Purpose |
|------|------|---------|
| **Basecall** | Dorado / POD5 | Basecalling & POD5 handling |
| **QC** | NanoPlot, PycoQC, Chopper, PyChopper | Quality control & trimming |
| **Align** | Minimap2 + Samtools | Splice-aware alignment |
| **Quantify** | featureCounts, bambu, oarfish, IsoQuant, StringTie2 | Gene/transcript quantification |
| **DEG** | DESeq2 + apeglm, edgeR, limma-voom | Differential expression |
| **Splice/Enrich** | IsoformSwitchAnalyzeR, DEXSeq, clusterProfiler + fgsea | Isoform switching, exon usage, enrichment |
| **Mods** | modkit, m6Anet | Modified base detection |
| **Report** | Interactive HTML | Volcano, PCA, tables, watch genes |

**Presets available:** Quick RNA-seq, Full Isoform, Direct RNA, Modifications, Clinical, Comprehensive, **Custom Pipeline**

---

## Folder Structure (Auto-created)

```
~/pranomics2_data/
├── data/           ← Your FASTQ files here
│   ├── sample1/
│   │   └── reads.fastq.gz
│   └── sample2/
│       └── reads.fastq.gz
├── ref/            ← Reference genomes (auto-download or add yours)
│   ├── genome.fa
│   └── annotation.gtf
├── output/         ← Results appear here
└── config.yaml     ← Your settings
```

---

## Commands

```bash
pranomics2              # Main menu / auto-run if data present
pranomics2 init         # Setup folders & download reference genomes
pranomics2 check        # System check (GPU, disk, refs)
pranomics2 auto ~/data/  # Auto-detect + configure + run
pranomics2 setup        # Interactive configuration wizard
pranomics2 env          # Build conda environments
pranomics2 report       # Generate interactive HTML report
pranomics2 status       # Check pipeline status
pranomics2 sra SRR26711333  # Download SRA data
pranomics2 sra --list   # List recommended datasets
pranomics2 cost --estimate quick-rna --samples 3  # Cost estimation
pranomics2 --manual     # Show user manual
```

---

## Pipeline Presets

| # | Pipeline | Chemistry | Time | GPU | Best For |
|---|----------|-----------|------|-----|----------|
| 1 | **Quick RNA-seq** | cDNA | 30-60 min | No | Gene-level DE, beginners |
| 2 | **Full Isoform** | cDNA | 2-4 hr | No | Novel isoforms, switching, enrichment |
| 3 | **Direct RNA-seq** | dRNA | 1-2 hr | No | Native RNA, native mods |
| 4 | **Mod Discovery** | dRNA | 2-3 hr | **GPU** | m6A, epitranscriptomics |
| 5 | **Clinical Fast** | cDNA | 20-40 min | No | Diagnostics, minimal |
| 6 | **Comprehensive** | cDNA | 4-8 hr | **GPU** | Everything, publication-ready |
| 7 | **Custom Pipeline** | Any | Variable | Optional | Full control over every stage |

---

## Key Features

### 🔍 Auto-Detection
- **Input type**: Detects FASTQ, POD5, BAM automatically
- **Chemistry**: Infers cDNA vs dRNA from data
- **Barcoding**: Detects barcode folders automatically
- **References**: Finds genome/annotation in `ref/`

### 🎯 7 Pipeline Presets + Custom
| Preset | Best For | Time | GPU |
|--------|----------|------|-----|
| Quick RNA-seq | Gene-level DE, beginners | 30-60 min | No |
| Full Isoform | Novel isoforms, switching | 2-4 hr | No |
| Direct RNA-seq | Native RNA, modifications | 1-2 hr | No |
| Mod Discovery | m6A, epitranscriptomics | 2-3 hr | **GPU** |
| Clinical Fast | Diagnostics, minimal | 20-40 min | No |
| Comprehensive | Everything, publication-ready | 4-8 hr | **GPU** |
| **Custom** | Full control, per-stage tools | Variable | Optional |

### 🔧 Per-Stage Tool Selection (Custom Pipeline)
| Stage | Available Tools |
|-------|-----------------|
| **Basecall** | none, dorado, pod5 |
| **QC** | nanoplot, pycoqc, chopper, pychopper |
| **Align** | minimap2, skip |
| **Quantify** | featurecounts, oarfish, bambu, isoquant, stringtie2 |
| **DEG** | deseq2, edger, limma_voom |
| **Splice/Enrich** | iswitch, dexseq, clusterprofiler |
| **Mods** | modkit, m6anet |

### 🔁 Auto-Resume & Checkpointing
- **File-level resume**: SHA256 hash tracking - skips completed files
- **Chunk-level resume**: SQLite tracks PENDING/RUNNING/DONE/FAILED per chunk
- **DEG checkpoints**: Auto-saves at threshold (default 250k mapped reads)
- **Jaccard stability**: Tracks DEG rank stability across checkpoints
- **Gene saturation**: Tracks gene detection saturation over time
- **Pause/Resume**: `p` key in TUI pauses watcher without losing queue
- **Crash recovery**: Restart `pranomics2 run` - skips completed, resumes from last checkpoint

### 🔁 Auto-Retry & Error Diagnostics
- **Auto-retry**: Exponential backoff (5s → 10s → 20s... max 60s)
- **Max retries**: Configurable (default 2)
- **Smart error analysis** with 18 error patterns:
  - File not found → checks paths
  - Permission denied → checks permissions
  - Out of memory / disk full → suggests cleanup
  - Missing binary → suggests `pranomics2 env`
  - Missing config → guides to `pranomics2 init/setup`
  - Out of memory/disk → suggests cleanup
  - Network issues → suggests retry
  - Tool-specific: minimap2, featureCounts, DESeq2/R, segfaults
- **Structured diagnosis**: Error type, likely cause, suggested fix, retryability, docs URL
- **Auto-retry** for transient errors (max 2 retries, exponential backoff 5s→10s→20s)

### 🧬 SRA Integration
```bash
pranomics2 sra --list           # List recommended ONT datasets
pranomics2 sra SRR26711333      # Download E. coli cDNA
pranomics2 sra SRR32815048      # Download P. falciparum dRNA
```

### 🐳 Container Export
```bash
pranomics2 dockerize --output ./docker_export --build --singularity
# Generates Dockerfile, Singularity.def, build.sh, README
```

### 💰 Cost Estimation
```bash
pranomics2 cost --estimate quick-rna --samples 3 --provider aws
# Output: Quick RNA-seq (3 samples, aws): CPU 1.5h, GPU 0h, Est. $0.0675
```

### 📊 Interactive HTML Report (14 Sections)
| Section | Content |
|-------|---------|
| Dashboard | Stats cards, pipeline stages, watch genes CPM |
| QC | NanoPlot, PycoQC per sample |
| Alignment | Mapping rates, BAM stats |
| Quantification | Gene/transcript counts tables |
| DEG | Volcano, PCA, searchable tables per method |
| Checkpoints | Jaccard stability, gene saturation curves |
| Watch Genes | Live CPM trajectories |
| Isoform Switching | IsoformSwitchAnalyzeR outputs |
| Exon Usage | DEXSeq results |
| Enrichment | GO/KEGG/GSEA dotplots |
| Modifications | modkit/m6anet results |
| System | CPU/RAM/GPU, tool versions |

---

## Auto-Resume & Crash Recovery

| Feature | How it Works |
|---------|--------------|
| **File-level** | SHA256 hash - skips already-processed files |
| **Chunk-level** | SQLite tracks PENDING/RUNNING/DONE/FAILED per chunk |
| **DEG checkpoints** | Auto-saves every 250k mapped reads (configurable) |
| **Jaccard stability** | Tracks DEG rank stability across checkpoints |
| **Gene saturation** | Tracks gene detection saturation over time |
| **Pause/Resume** | `p` key in TUI pauses watcher without losing queue |
| **Crash recovery** | Restart `pranomics2 run` - skips completed, resumes from checkpoint |

### Auto-Resume on Crash/Restart
```bash
# After crash/power loss:
pranomics2 run
# → Watcher starts, skips completed chunks (SHA256 match)
# → Resumes from last DEG checkpoint
# → Auto-resumes incomplete chunks (resets RUNNING→PENDING)
```

### Manual Resume (if needed)
```bash
pranomics2 check    # System diagnostics
pranomics2 status   # Shows pending/completed chunks
pranomics2 run      # Resumes from last checkpoint
```

---

## SRA Toolkit Integration

```bash
pranomics2 sra --list          # List recommended ONT RNA-seq datasets
pranomics2 sra SRR26711333    # Download specific accession
pranomics2 sra SRR26711333 -o ~/data/ecoli  # Custom output
```

**Pre-curated small test datasets:**
| Accession | Organism | Chemistry | Reads | Size | Best For |
|-----------|----------|-----------|-------|------|----------|
| SRR26711333 | E. coli | cDNA | 124K | ~200MB | Quick test |
| SRR26711332 | E. coli | cDNA | 262K | ~423MB | Standard |
| SRR35270149 | P. falciparum | dRNA | 2.7M | 1.1 GB | dRNA test |
| SRR32815048 | P. falciparum | dRNA | 1.3M | 317 MB | Gametocytes |

---

## Container Support

```bash
# Export Docker + Singularity
pranomics2 dockerize --output ./docker_export --build --singularity

# Run with Docker
docker run -v ~/pranomics2_data:/workspace/pranomics2_data pranomics-ont:latest

# Run with Singularity (HPC)
singularity run pranomics-ont_latest.sif
```

---

## Cost Estimation

```bash
pranomics2 cost --estimate quick-rna --samples 3 --provider aws
# Quick RNA-seq (3 samples, aws):
#   CPU hours: 1.50
#   GPU hours: 0.00
#   Estimated cost: $0.0675

pranomics2 cost --estimate comprehensive --samples 5 --provider aws
# Comprehensive (5 samples, aws):
#   CPU hours: 20.00
#   GPU hours: 5.00
#   Estimated cost: $48.75
```

Supported providers: `aws`, `gcp`, `azure`, `local` (local = $0)

---

## Folder Structure

```
~/pranomics2_data/
├── data/           ← Your FASTQ files here
│   ├── sample1/
│   │   └── reads.fastq.gz
│   └── sample2/
│       └── reads.fastq.gz
├── ref/            ← Reference genomes (auto-download or add yours)
│   ├── genome.fa
│   └── annotation.gtf
├── output/         ← Results appear here
│   ├── samples/
│   ├── deg_checkpoints/
│   ├── isoform_checkpoints/
│   └── report/
└── config.yaml     ← Your settings
```

---

## Requirements

- Python ≥3.10
- Linux/WSL2 (for conda environments)
- 8GB+ RAM recommended
- NVIDIA GPU optional (for Dorado basecalling)
- micromamba/conda (auto-installed if missing)

---

## License

MIT

---

## Citation

If you use PRANOMICS-2 in your research, please cite:

```
PRANOMICS-2: ONT RNA-seq Analysis Pipeline
https://github.com/pranomics/pranomics2
```

---

## Support

- **Documentation**: https://pranomics.readthedocs.io
- **Issues**: https://github.com/pranomics/pranomics2/issues
- **Discussions**: https://github.com/pranomics/pranomics2/discussions