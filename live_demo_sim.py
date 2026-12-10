import gzip
import random
import time
from pathlib import Path
import yaml

BASE = Path("demo_run")
WATCH = BASE / "watch"
OUT = BASE / "results"
REF_DIR = BASE / "ref"

for d in (WATCH, OUT, REF_DIR):
    d.mkdir(parents=True, exist_ok=True)

genes = {
    "GAPDH":  (100,  600,  "+", 40, 40),
    "ACTB":   (1000, 1500, "+", 35, 35),
    "MYC":    (2000, 2500, "+", 8,  65),
    "CDKN1A": (3000, 3500, "+", 10, 55),
    "TP53":   (4000, 4500, "+", 45, 10),
}

rng = random.Random(42)
chrom_seq = ["A"] * 5000
gene_seqs = {}
gtf_lines = []

for gname, (start, end, strand, _, _) in genes.items():
    seq = "".join(rng.choices("ACGT", k=end - start))
    chrom_seq[start:end] = list(seq)
    gene_seqs[gname] = seq
    gtf_lines.append(
        f'chr1\tsim\texon\t{start+1}\t{end}\t.\t{strand}\t.\tgene_id "{gname}"; transcript_id "{gname}.1";'
    )

fa_path = REF_DIR / "chr1.fa"
gtf_path = REF_DIR / "genes.gtf"
fa_path.write_text(">chr1\n" + "".join(chrom_seq) + "\n")
gtf_path.write_text("\n".join(gtf_lines) + "\n")

samples = [
    ("barcode01", "Control_Rep1", "Control"),
    ("barcode02", "Control_Rep2", "Control"),
    ("barcode03", "Treated_Rep1", "Treated"),
    ("barcode04", "Treated_Rep2", "Treated"),
]
ss_path = BASE / "samplesheet.csv"
ss_path.write_text(
    "barcode,sample_id,condition\n" + "\n".join(f"{b},{s},{c}" for b, s, c in samples) + "\n"
)

cfg = {
    "watch_dir": str(WATCH.resolve()),
    "output_dir": str(OUT.resolve()),
    "genome_fa": str(fa_path.resolve()),
    "annotation_gtf": str(gtf_path.resolve()),
    "samplesheet": str(ss_path.resolve()),
    "library_chemistry": "cDNA",
    "watch_genes": ["MYC", "CDKN1A", "TP53", "GAPDH"],
    "deg_checkpoint_threshold": 1200,
    "selected_tools": {
        "basecall": [],
        "qc": ["chopper"],
        "align": ["minimap2", "samtools"],
        "quant": ["featureCounts"],
        "deg": ["DESeq2"],
        "splice_enrich": [],
        "mods": [],
    },
}
cfg_path = BASE / "demo_config.yaml"
cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False))

print(f"Prepared demo config at: {cfg_path.resolve()}")
print("Starting live MinKNOW chunk stream (Ctrl+C to stop)...")

for batch_idx in range(1, 11):
    for barcode, sample_id, cond in samples:
        bdir = WATCH / barcode
        bdir.mkdir(exist_ok=True)
        weights = [genes[g][3 if cond == "Control" else 4] for g in genes]
        gene_names = list(genes.keys())

        fq_tmp = bdir / f".tmp_batch_{batch_idx:04d}.fastq.gz"
        fq_final = bdir / f"SIM_pass_{barcode}_{batch_idx:04d}.fastq.gz"

        with gzip.open(fq_tmp, "wt") as fh:
            for r_i in range(300):
                chosen = rng.choices(gene_names, weights=weights, k=1)[0]
                seq = gene_seqs[chosen]
                qual = "I" * len(seq)
                fh.write(f"@{sample_id}_b{batch_idx}_r{r_i}_{chosen}\n{seq}\n+\n{qual}\n")

        fq_tmp.rename(fq_final)
    print(f"[MinKNOW Sim] Flushed batch {batch_idx}/10 (1,200 reads across 4 barcodes)")
    time.sleep(4)

print("Simulation complete.")
