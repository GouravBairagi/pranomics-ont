#!/usr/bin/env Rscript

suppressPackageStartupMessages({
  library(optparse)
  library(readr)
  library(dplyr)
  library(tibble)
})

option_list <- list(
  make_option(c("--counts"), type="character", help="Path to master_transcript_counts.tsv"),
  make_option(c("--samplesheet"), type="character", help="Path to samplesheet.csv"),
  make_option(c("--enrich"), type="logical", default=FALSE, help="Run clusterProfiler enrichment"),
  make_option(c("--outdir"), type="character", help="Output directory")
)

opt_parser <- OptionParser(option_list=option_list)
opt <- parse_args(opt_parser)

if (is.null(opt$counts) || is.null(opt$samplesheet) || is.null(opt$outdir)) {
  print_help(opt_parser)
  quit(status=1)
}

dir.create(opt$outdir, recursive=TRUE, showWarnings=FALSE)

counts <- read_tsv(opt$counts, show_col_types=FALSE)
samplesheet <- read_csv(opt$samplesheet, show_col_types=FALSE)

if (!"sample_id" %in% colnames(samplesheet) || !"condition" %in% colnames(samplesheet)) {
  stop("samplesheet must contain 'sample_id' and 'condition' columns")
}

counts_mat <- counts %>%
  column_to_rownames("sample_id") %>%
  as.matrix() %>%
  t()

common_samples <- intersect(colnames(counts_mat), samplesheet$sample_id)
if (length(common_samples) == 0) {
  stop("No matching samples between counts and samplesheet")
}

counts_mat <- counts_mat[, common_samples, drop=FALSE]
samplesheet <- samplesheet %>% filter(sample_id %in% common_samples) %>% arrange(match(sample_id, common_samples))
condition <- factor(samplesheet$condition)

run_iswitch <- function(counts_mat, condition, outdir) {
  if (!requireNamespace("IsoformSwitchAnalyzeR", quietly=TRUE)) {
    warning("IsoformSwitchAnalyzeR not installed, skipping")
    return(NULL)
  }
  library(IsoformSwitchAnalyzeR)

  tryCatch({
    switchAnalyzeRlist <- importRdata(
      isoformCountMatrix=counts_mat,
      isoformRepExpression=NULL,
      designMatrix=data.frame(sampleID=colnames(counts_mat), condition=condition),
      isoformExonAnnotation=NULL,
      isoformNtFasta=NULL,
      showProgress=FALSE
    )

    switchAnalyzeRlist <- isoformSwitchTestDEXSeq(switchAnalyzeRlist, reduceToSwitchingGenes=TRUE)

    if (!is.null(switchAnalyzeRlist$isoformFeatures)) {
      write_tsv(switchAnalyzeRlist$isoformFeatures, file.path(outdir, "iswitch_isoform_features.tsv"))
    }
    if (!is.null(switchAnalyzeRlist$geneFeatures)) {
      write_tsv(switchAnalyzeRlist$geneFeatures, file.path(outdir, "iswitch_gene_features.tsv"))
    }

    if (requireNamespace("ggplot2", quietly=TRUE)) {
      library(ggplot2)
      p <- switchPlot(switchAnalyzeRlist, plotType="volcano")
      ggsave(file.path(outdir, "iswitch_volcano.pdf"), p, width=8, height=6)
    }

    return(switchAnalyzeRlist)
  }, error=function(e) {
    warning(sprintf("IsoformSwitchAnalyzeR failed: %s", e$message))
    return(NULL)
  })
}

run_dexseq <- function(counts_mat, condition, outdir) {
  if (!requireNamespace("DEXSeq", quietly=TRUE)) {
    warning("DEXSeq not installed, skipping")
    return(NULL)
  }
  library(DEXSeq)

  tryCatch({
    sampleData <- data.frame(sample=colnames(counts_mat), condition=condition)
    dxd <- DEXSeqDataSet(countData=counts_mat, sampleData=sampleData, design=~sample+exon+condition:exon)
    dxd <- estimateSizeFactors(dxd)
    dxd <- estimateDispersions(dxd)
    dxd <- testForDEU(dxd)
    dxd <- estimateExonFoldChanges(dxd, fitExpToVar="condition")

    res <- DEXSeqResults(dxd)
    res_df <- as.data.frame(res) %>% rownames_to_column("feature_id") %>% arrange(padj)

    write_tsv(res_df, file.path(outdir, "dexseq_results.tsv"))

    sig <- res_df %>% filter(padj < 0.05)
    write_tsv(sig, file.path(outdir, "dexseq_significant.tsv"))

    if (requireNamespace("ggplot2", quietly=TRUE)) {
      library(ggplot2)
      p <- ggplot(res_df, aes(log2FoldChange, -log10(padj))) +
        geom_point(alpha=0.5) +
        geom_point(data=sig, color="red") +
        theme_minimal() +
        labs(title="DEXSeq Exon Usage")
      ggsave(file.path(outdir, "dexseq_volcano.pdf"), p, width=8, height=6)
    }

    return(res_df)
  }, error=function(e) {
    warning(sprintf("DEXSeq failed: %s", e$message))
    return(NULL)
  })
}

run_clusterprofiler <- function(genes, outdir) {
  if (!requireNamespace("clusterProfiler", quietly=TRUE) || !requireNamespace("org.Hs.eg.db", quietly=TRUE)) {
    warning("clusterProfiler or org.Hs.eg.db not installed, skipping")
    return(NULL)
  }
  library(clusterProfiler)
  library(org.Hs.eg.db)

  ego <- enrichGO(gene=genes, OrgDb=org.Hs.eg.db, keyType="ENSEMBL", ont="BP", pAdjustMethod="BH", qvalueCutoff=0.05)
  if (!is.null(ego) && nrow(ego@result) > 0) {
    write_tsv(ego@result, file.path(outdir, "clusterProfiler_GO_BP.tsv"))
  }

  ekegg <- enrichKEGG(gene=genes, organism="hsa", keyType="kegg", pAdjustMethod="BH", qvalueCutoff=0.05)
  if (!is.null(ekegg) && nrow(ekegg@result) > 0) {
    write_tsv(ekegg@result, file.path(outdir, "clusterProfiler_KEGG.tsv"))
  }

  if (requireNamespace("fgsea", quietly=TRUE)) {
    library(fgsea)
    pathways <- gmtPathways(system.file("extdata", "c2.cp.v7.5.1.entrez.gmt", package="fgsea"))
    ranks <- setNames(-log10(ego@result$pvalue), ego@result$ID)
    fgseaRes <- fgsea(pathways, ranks, minSize=15, maxSize=500)
    write_tsv(fgseaRes, file.path(outdir, "fgsea_results.tsv"))
  }

  return(NULL)
}

cat("Running isoform switching analysis...\n")
iswitch_result <- run_iswitch(counts_mat, condition, opt$outdir)

cat("Running differential exon usage (DEXSeq)...\n")
dexseq_result <- run_dexseq(counts_mat, condition, opt$outdir)

if (opt$enrich) {
  all_genes <- unique(c(
    if (!is.null(iswitch_result)) iswitch_result$isoformFeatures$gene_id else NULL,
    if (!is.null(dexseq_result)) dexseq_result$feature_id else NULL
  ))
  if (length(all_genes) > 0) {
    cat("Running functional enrichment...\n")
    run_clusterprofiler(all_genes, opt$outdir)
  }
}

cat(sprintf("Isoform analysis completed. Output: %s\n", opt$outdir))