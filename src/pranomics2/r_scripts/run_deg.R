#!/usr/bin/env Rscript

suppressPackageStartupMessages({
  library(optparse)
  library(readr)
  library(dplyr)
  library(tibble)
})

option_list <- list(
  make_option(c("--counts"), type="character", help="Path to master_gene_counts.tsv"),
  make_option(c("--samplesheet"), type="character", help="Path to samplesheet.csv"),
  make_option(c("--method"), type="character", default="deseq2", help="DEG method: deseq2, edger, limma_voom"),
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

run_deseq2 <- function(counts_mat, condition, outdir) {
  if (!requireNamespace("DESeq2", quietly=TRUE)) {
    stop("DESeq2 not installed")
  }
  library(DESeq2)

  dds <- DESeqDataSetFromMatrix(countData=counts_mat, colData=DataFrame(condition=condition), design=~condition)
  dds <- dds[rowSums(counts(dds)) > 1, ]

  if (nrow(dds) == 0) {
    warning("No genes with sufficient counts")
    return(NULL)
  }

  tryCatch({
    dds <- DESeq(dds, quiet=TRUE)
    res <- results(dds, cooksCutoff=FALSE)
    if (requireNamespace("apeglm", quietly=TRUE)) {
      res <- lfcShrink(dds, coef=2, type="apeglm", quiet=TRUE)
    }
  }, error=function(e) {
    warning(sprintf("DESeq2 failed: %s", e$message))
    return(NULL)
  })

  if (is.null(res)) return(NULL)

  res_df <- as.data.frame(res) %>%
    rownames_to_column("gene_id") %>%
    arrange(padj)

  write_tsv(res_df, file.path(outdir, "deseq2_all_genes.tsv"))

  sig <- res_df %>% filter(padj < 0.05)
  write_tsv(sig, file.path(outdir, "deseq2_significant_degs.tsv"))

  if (requireNamespace("ggplot2", quietly=TRUE) && requireNamespace("EnhancedVolcano", quietly=TRUE)) {
    library(ggplot2)
    library(EnhancedVolcano)
    p <- EnhancedVolcano(res_df, lab=res_df$gene_id, x="log2FoldChange", y="padj", pCutoff=0.05, FCcutoff=1)
    ggsave(file.path(outdir, "deseq2_volcano.pdf"), p, width=8, height=6)
  }

  if (requireNamespace("ggplot2", quietly=TRUE)) {
    library(ggplot2)
    vsd <- vst(dds, blind=FALSE)
    pca_data <- plotPCA(vsd, intgroup="condition", returnData=TRUE)
    percentVar <- round(100 * attr(pca_data, "percentVar"))
    p <- ggplot(pca_data, aes(PC1, PC2, color=condition)) +
      geom_point(size=3) +
      xlab(paste0("PC1: ", percentVar[1], "% variance")) +
      ylab(paste0("PC2: ", percentVar[2], "% variance")) +
      theme_minimal()
    ggsave(file.path(outdir, "deseq2_pca.pdf"), p, width=6, height=5)
  }

  return(list(all=res_df, significant=sig))
}

run_edger <- function(counts_mat, condition, outdir) {
  if (!requireNamespace("edgeR", quietly=TRUE)) {
    stop("edgeR not installed")
  }
  library(edgeR)

  group <- condition
  y <- DGEList(counts=counts_mat, group=group)
  keep <- filterByExpr(y)
  y <- y[keep, , keep.lib.sizes=FALSE]

  if (nrow(y) == 0) {
    warning("No genes with sufficient counts")
    return(NULL)
  }

  y <- calcNormFactors(y)
  design <- model.matrix(~group)
  y <- estimateDisp(y, design)

  tryCatch({
    fit <- glmQLFit(y, design)
    qlf <- glmQLFTest(fit, coef=2)
    res <- topTags(qlf, n=Inf)$table
  }, error=function(e) {
    warning(sprintf("edgeR failed: %s", e$message))
    return(NULL)
  })

  if (is.null(res)) return(NULL)

  res_df <- as.data.frame(res) %>%
    rownames_to_column("gene_id") %>%
    arrange(FDR)

  write_tsv(res_df, file.path(outdir, "edger_all_genes.tsv"))

  sig <- res_df %>% filter(FDR < 0.05)
  write_tsv(sig, file.path(outdir, "edger_significant_degs.tsv"))

  if (requireNamespace("ggplot2", quietly=TRUE)) {
    library(ggplot2)
    p <- ggplot(res_df, aes(logFC, -log10(FDR))) +
      geom_point(alpha=0.5) +
      geom_point(data=sig, color="red") +
      theme_minimal() +
      labs(title="edgeR Volcano Plot")
    ggsave(file.path(outdir, "edger_volcano.pdf"), p, width=8, height=6)

    plotMDS(y, labels=colnames(y), col=as.numeric(group))
    dev.copy2pdf(file=file.path(outdir, "edger_mds.pdf"), width=6, height=5)
  }

  return(list(all=res_df, significant=sig))
}

run_limma_voom <- function(counts_mat, condition, outdir) {
  if (!requireNamespace("limma", quietly=TRUE) || !requireNamespace("edgeR", quietly=TRUE)) {
    stop("limma or edgeR not installed")
  }
  library(limma)
  library(edgeR)

  group <- condition
  y <- DGEList(counts=counts_mat, group=group)
  keep <- filterByExpr(y)
  y <- y[keep, , keep.lib.sizes=FALSE]

  if (nrow(y) == 0) {
    warning("No genes with sufficient counts")
    return(NULL)
  }

  y <- calcNormFactors(y)
  design <- model.matrix(~group)

  tryCatch({
    v <- voom(y, design, plot=FALSE)
    fit <- lmFit(v, design)
    fit <- eBayes(fit)
    res <- topTable(fit, coef=2, number=Inf, sort.by="P")
  }, error=function(e) {
    warning(sprintf("limma-voom failed: %s", e$message))
    return(NULL)
  })

  if (is.null(res)) return(NULL)

  res_df <- as.data.frame(res) %>%
    rownames_to_column("gene_id") %>%
    arrange(adj.P.Val)

  write_tsv(res_df, file.path(outdir, "limma_voom_all_genes.tsv"))

  sig <- res_df %>% filter(adj.P.Val < 0.05)
  write_tsv(sig, file.path(outdir, "limma_voom_significant_degs.tsv"))

  if (requireNamespace("ggplot2", quietly=TRUE)) {
    library(ggplot2)
    p <- ggplot(res_df, aes(logFC, -log10(adj.P.Val))) +
      geom_point(alpha=0.5) +
      geom_point(data=sig, color="red") +
      theme_minimal() +
      labs(title="limma-voom Volcano Plot")
    ggsave(file.path(outdir, "limma_voom_volcano.pdf"), p, width=8, height=6)
  }

  return(list(all=res_df, significant=sig))
}

result <- switch(opt$method,
  deseq2 = run_deseq2(counts_mat, condition, opt$outdir),
  edger = run_edger(counts_mat, condition, opt$outdir),
  limma_voom = run_limma_voom(counts_mat, condition, opt$outdir),
  stop("Unknown method: ", opt$method)
)

if (is.null(result)) {
  warning("DEG analysis returned NULL - likely low counts")
  quit(status=0)
}

if (opt$enrich && !is.null(result$significant) && nrow(result$significant) > 0) {
  if (requireNamespace("clusterProfiler", quietly=TRUE) && requireNamespace("org.Hs.eg.db", quietly=TRUE)) {
    library(clusterProfiler)
    library(org.Hs.eg.db)

    genes <- result$significant$gene_id
    ego <- enrichGO(gene=genes, OrgDb=org.Hs.eg.db, keyType="ENSEMBL", ont="BP", pAdjustMethod="BH", qvalueCutoff=0.05)
    if (!is.null(ego) && nrow(ego@result) > 0) {
      write_tsv(ego@result, file.path(opt$outdir, "clusterProfiler_GO_BP.tsv"))
    }

    ekegg <- enrichKEGG(gene=genes, organism="hsa", keyType="kegg", pAdjustMethod="BH", qvalueCutoff=0.05)
    if (!is.null(ekegg) && nrow(ekegg@result) > 0) {
      write_tsv(ekegg@result, file.path(opt$outdir, "clusterProfiler_KEGG.tsv"))
    }
  }
}

cat(sprintf("DEG analysis (%s) completed. Output: %s\n", opt$method, opt$outdir))