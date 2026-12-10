# PRANOMICS-2

**Simple • Automated • Reproducible** ONT RNA-seq Analysis Pipeline

```bash
pip install pranomics2
pranomics2
```

That's it. Put your FASTQ files in `~/pranomics2_data/data/`, run `pranomics2`, pick a number.

---

## Quick Start

```bash
# 1. Install
pip install pranomics2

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
| **QC** | NanoPlot | Read quality plots |
| **Align** | Minimap2 | Splice-aware alignment |
| **Quantify** | featureCounts | Gene-level counts |
| **DEG** | DESeq2 + apeglm | Differential expression |
| **Report** | Interactive HTML | Volcano, PCA, tables, watch genes |

**Presets available:** Quick RNA-seq, Full Isoform, Direct RNA, Modifications, Clinical, Comprehensive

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
pranomics2 init         # Setup folders & download references
pranomics2 setup        # Interactive configuration wizard
pranomics2 doctor       # System check (GPU, disk, refs)
pranomics2 env          # Build conda environments
pranomics2 report       # Generate interactive HTML report
pranomics2 status       # Check pipeline status
pranomics2 --manual     # Show user manual
```

---

## Features

- **Auto-detection**: Finds FASTQ in `data/`, references in `ref/`
- **6 Preset pipelines**: Quick, Isoform, dRNA, Mods, Clinical, Comprehensive
- **Live monitoring**: TUI with CPU/RAM, watch genes CPM, DEG checkpoints
- **Crash-proof**: SQLite ledger resumes from failure
- **DEG stability**: Jaccard rank stability + gene saturation tracking
- **Interactive report**: Single HTML with 14 sections, dark mode, downloadable

---

## Requirements

- Python ≥3.10
- Linux/WSL2 (for conda environments)
- 8GB+ RAM recommended
- NVIDIA GPU optional (for Dorado basecalling)

---

## License

MIT