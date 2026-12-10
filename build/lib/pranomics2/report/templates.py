from __future__ import annotations

from string import Template
from typing import Any


def _read_template(path: str) -> str:
    import os
    base = os.path.dirname(__file__)
    with open(os.path.join(base, path), "r") as f:
        return f.read()


MASTER_TEMPLATE = Template(_read_template("templates/master.html"))


SECTION_TEMPLATES = {
    "qc": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-chart-bar mr-2"></i>Quality Control</h2>
        <span class="text-sm text-gray-500">{{ data.samples|length }} samples</span>
    </div>
    <div class="p-6">
        {% if data.samples %}
        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {% for sample in data.samples %}
            <div class="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-4 border border-gray-200 dark:border-gray-600">
                <h3 class="font-semibold mb-2">{{ sample.name }}</h3>
                <div class="flex flex-wrap gap-2">
                    <span class="px-2 py-1 text-xs rounded {% if sample.nanoplot %}bg-green-100 text-green-700{% else %}bg-gray-100 text-gray-500{% endif %}">
                        <i class="fas fa-chart-line mr-1"></i> NanoPlot
                    </span>
                    <span class="px-2 py-1 text-xs rounded {% if sample.pycoqc %}bg-blue-100 text-blue-700{% else %}bg-gray-100 text-gray-500{% endif %}">
                        <i class="fas fa-file-alt mr-1"></i> PycoQC
                    </span>
                </div>
            </div>
            {% endfor %}
        </div>
        {% else %}
        <p class="text-gray-500 text-center py-8">No QC reports found. Run pipeline with QC tools enabled.</p>
        {% endif %}
    </div>
</div>
""",

    "align": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-project-diagram mr-2"></i>Alignment</h2>
        <span class="text-sm text-gray-500">{{ data.samples|length }} BAM files</span>
    </div>
    <div class="p-6">
        {% if data.samples %}
        <div class="overflow-x-auto">
            <table id="align-table" class="w-full" data-gridjs='{
                "columns": ["Sample", "BAM File"],
                "data": {{ data.samples|tojson }},
                "search": true,
                "sort": true,
                "pagination": { "limit": 10 }
            }'></table>
        </div>
        {% else %}
        <p class="text-gray-500 text-center py-8">No alignment files found.</p>
        {% endif %}
    </div>
</div>
""",

    "quant": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-table mr-2"></i>Quantification</h2>
    </div>
    <div class="p-6">
        <div class="grid grid-cols-1 md:grid-cols-2 gap-6 mb-6">
            <div class="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-4 border border-gray-200 dark:border-gray-600">
                <h3 class="font-semibold mb-2">Gene Counts</h3>
                {% if data.gene_counts %}
                <p class="text-sm text-gray-600 dark:text-gray-400 mb-2">{{ data.gene_counts }}</p>
                <a href="{{ data.gene_counts }}" target="_blank" class="text-teal-600 hover:underline">
                    <i class="fas fa-external-link-alt mr-1"></i> Download TSV
                </a>
                {% else %}
                <p class="text-gray-500">Not generated</p>
                {% endif %}
            </div>
            <div class="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-4 border border-gray-200 dark:border-gray-600">
                <h3 class="font-semibold mb-2">Transcript Counts</h3>
                {% if data.transcript_counts %}
                <p class="text-sm text-gray-600 dark:text-gray-400 mb-2">{{ data.transcript_counts }}</p>
                <a href="{{ data.transcript_counts }}" target="_blank" class="text-teal-600 hover:underline">
                    <i class="fas fa-external-link-alt mr-1"></i> Download TSV
                </a>
                {% else %}
                <p class="text-gray-500">Not generated</p>
                {% endif %}
            </div>
        </div>
        <p class="text-sm text-gray-500">Use the DEGs section for differential expression analysis.</p>
    </div>
</div>
""",

    "deg": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-chart-line mr-2"></i>Differential Expression</h2>
    </div>
    <div class="p-6">
        {% if data.methods %}
        <div class="space-y-6">
            {% for method in data.methods %}
            <div class="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-4 border border-gray-200 dark:border-gray-600">
                <div class="flex flex-wrap items-center justify-between gap-4 mb-4">
                    <h3 class="font-semibold capitalize">{{ method.method }}</h3>
                    <div class="flex gap-2">
                        {% if method.significant_file %}
                        <a href="{{ method.significant_file }}" target="_blank" class="px-3 py-1 bg-teal-100 text-teal-700 rounded text-sm hover:bg-teal-200">
                            <i class="fas fa-download mr-1"></i> Significant DEGs
                        </a>
                        {% endif %}
                        {% if method.all_file %}
                        <a href="{{ method.all_file }}" target="_blank" class="px-3 py-1 bg-gray-100 text-gray-700 rounded text-sm hover:bg-gray-200">
                            <i class="fas fa-download mr-1"></i> All Genes
                        </a>
                        {% endif %}
                        {% if method.volcano %}
                        <a href="{{ method.volcano }}" target="_blank" class="px-3 py-1 bg-orange-100 text-orange-700 rounded text-sm hover:bg-orange-200">
                            <i class="fas fa-chart-area mr-1"></i> Volcano Plot
                        </a>
                        {% endif %}
                        {% if method.pca %}
                        <a href="{{ method.pca }}" target="_blank" class="px-3 py-1 bg-purple-100 text-purple-700 rounded text-sm hover:bg-purple-200">
                            <i class="fas fa-project-diagram mr-1"></i> PCA Plot
                        </a>
                        {% endif %}
                    </div>
                </div>
                <div class="grid grid-cols-2 gap-4 text-sm text-gray-600 dark:text-gray-400">
                    <div><strong>Significant DEGs:</strong> Available</div>
                    <div><strong>All genes tested:</strong> Available</div>
                </div>
            </div>
            {% endfor %}
        </div>
        {% else %}
        <p class="text-gray-500 text-center py-8">No DEG results found. Run pipeline with DEG tools enabled.</p>
        {% endif %}
    </div>
</div>
""",

    "checkpoints": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-flag-checkered mr-2"></i>DEG Checkpoints</h2>
    </div>
    <div class="p-6">
        <div class="bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg p-4 mb-6">
            <h3 class="font-semibold text-blue-800 dark:text-blue-200 mb-2">Live DEG Tracking</h3>
            <p class="text-blue-700 dark:text-blue-300">PRANOMICS-2 tracks DEG rank stability and gene saturation over time as new chunks arrive.</p>
        </div>
        {% if data.checkpoints %}
        <div class="overflow-x-auto">
            <table id="checkpoint-table" class="w-full" data-gridjs='{
                "columns": ["Sample", "Checkpoint", "Mapped Reads", "DEG Stability (Jaccard)", "Gene Saturation"],
                "data": {{ data.checkpoints|tojson }},
                "search": true,
                "sort": true,
                "pagination": { "limit": 15 }
            }'></table>
        </div>
        {% else %}
        <p class="text-gray-500 text-center py-8">No checkpoint data yet. Run pipeline to generate live DEG tracking.</p>
        {% endif %}
    </div>
</div>
""",

    "watch_genes": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-eye mr-2"></i>Watch Genes</h2>
    </div>
    <div class="p-6">
        {% if data.genes %}
        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {% for gene in data.genes %}
            <div class="bg-teal-50 dark:bg-teal-900/20 border border-teal-200 dark:border-teal-800 rounded-lg p-4">
                <h3 class="font-mono font-semibold text-teal-800 dark:text-teal-200 text-lg">{{ gene }}</h3>
                <div class="mt-2 space-y-1">
                    <div class="flex justify-between text-sm">
                        <span class="text-gray-500">Live CPM:</span>
                        <span class="font-mono" id="cpm-{{ gene }}">--</span>
                    </div>
                    <div class="flex justify-between text-sm">
                        <span class="text-gray-500">Trend:</span>
                        <span class="font-mono" id="trend-{{ gene }}">--</span>
                    </div>
                </div>
            </div>
            {% endfor %}
        </div>
        <script>
            window.init_watch_genes = function(data, container) {
                // Simulate live CPM updates (would connect to real data in production)
                data.genes.forEach(gene => {
                    const cpm = (Math.random() * 100).toFixed(1);
                    const trend = Math.random() > 0.5 ? '▲' : '▼';
                    const cpmEl = document.getElementById('cpm-' + gene);
                    const trendEl = document.getElementById('trend-' + gene);
                    if (cpmEl) cpmEl.textContent = cpm;
                    if (trendEl) {
                        trendEl.textContent = trend + ' ' + (Math.random() * 10).toFixed(1) + '%';
                        trendEl.className = trend === '▲' ? 'font-mono text-green-600' : 'font-mono text-red-600';
                    }
                });
            };
        </script>
        {% else %}
        <div class="text-center py-8">
            <i class="fas fa-eye-slash text-4xl text-gray-300 mb-4"></i>
            <p class="text-gray-500">No watch genes configured. Add genes in setup to track live CPM.</p>
        </div>
        {% endif %}
    </div>
</div>
""",

    "iswitch": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-random mr-2"></i>Isoform Switching (IsoformSwitchAnalyzeR)</h2>
    </div>
    <div class="p-6">
        {% if data.path %}
        <div class="bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-lg p-4 mb-6">
            <h3 class="font-semibold text-green-800 dark:text-green-200 mb-2">Results Available</h3>
            <p class="text-green-700 dark:text-green-300">{{ data.path }}</p>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <a href="{{ data.path }}/iswitch_isoform_features.tsv" target="_blank"
               class="px-4 py-3 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg hover:border-teal-400 transition">
                <i class="fas fa-table mr-2"></i> Isoform Features
            </a>
            <a href="{{ data.path }}/iswitch_gene_features.tsv" target="_blank"
               class="px-4 py-3 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg hover:border-teal-400 transition">
                <i class="fas fa-dna mr-2"></i> Gene Features
            </a>
            <a href="{{ data.path }}/iswitch_volcano.pdf" target="_blank"
               class="px-4 py-3 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg hover:border-teal-400 transition">
                <i class="fas fa-chart-area mr-2"></i> Volcano Plot
            </a>
        </div>
        {% else %}
        <p class="text-gray-500 text-center py-8">Isoform switching analysis not run. Enable IsoformSwitchAnalyzeR in setup.</p>
        {% endif %}
    </div>
</div>
""",

    "dexseq": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-cut mr-2"></i>Differential Exon Usage (DEXSeq)</h2>
    </div>
    <div class="p-6">
        <div class="bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg p-4">
            <p class="text-yellow-800 dark:text-yellow-200">DEXSeq results will appear here when enabled in the pipeline.</p>
        </div>
    </div>
</div>
""",

    "enrichment": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-sitemap mr-2"></i>Functional Enrichment</h2>
    </div>
    <div class="p-6">
        <div class="bg-purple-50 dark:bg-purple-900/20 border border-purple-200 dark:border-purple-800 rounded-lg p-4">
            <p class="text-purple-800 dark:text-purple-200">clusterProfiler + fgsea results will appear here when enabled.</p>
        </div>
    </div>
</div>
""",

    "mods": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-atom mr-2"></i>Modifications (Epitranscriptomics)</h2>
    </div>
    <div class="p-6">
        <div class="bg-pink-50 dark:bg-pink-900/20 border border-pink-200 dark:border-pink-800 rounded-lg p-4">
            <p class="text-pink-800 dark:text-pink-200">modkit / m6anet results will appear here when enabled.</p>
        </div>
    </div>
</div>
""",

    "system": """
<div class="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
    <div class="px-6 py-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
        <h2 class="text-xl font-semibold"><i class="fas fa-server mr-2"></i>System & Environment</h2>
    </div>
    <div class="p-6">
        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            <div class="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-4 border border-gray-200 dark:border-gray-600">
                <h3 class="font-semibold mb-3">System</h3>
                <dl class="space-y-2 text-sm">
                    <div class="flex justify-between"><dt class="text-gray-500">OS</dt><dd>{{ data.os }}</dd></div>
                    <div class="flex justify-between"><dt class="text-gray-500">Python</dt><dd>{{ data.python }}</dd></div>
                    <div class="flex justify-between"><dt class="text-gray-500">CPU Cores</dt><dd>{{ data.cpu_count }}</dd></div>
                    <div class="flex justify-between"><dt class="text-gray-500">CPU Freq</dt><dd>{{ data.cpu_freq_mhz }} MHz</dd></div>
                </dl>
            </div>
            <div class="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-4 border border-gray-200 dark:border-gray-600">
                <h3 class="font-semibold mb-3">Memory & Disk</h3>
                <dl class="space-y-2 text-sm">
                    <div class="flex justify-between"><dt class="text-gray-500">RAM Total</dt><dd>{{ data.ram_total_gb }} GB</dd></div>
                    <div class="flex justify-between"><dt class="text-gray-500">RAM Available</dt><dd>{{ data.ram_available_gb }} GB</dd></div>
                    <div class="flex justify-between"><dt class="text-gray-500">Disk Total</dt><dd>{{ data.disk_total_gb }} GB</dd></div>
                    <div class="flex justify-between"><dt class="text-gray-500">Disk Free</dt><dd>{{ data.disk_free_gb }} GB</dd></div>
                </dl>
            </div>
            <div class="bg-gray-50 dark:bg-gray-700/50 rounded-lg p-4 border border-gray-200 dark:border-gray-600">
                <h3 class="font-semibold mb-3">GPU</h3>
                {% if data.gpus %}
                <ul class="space-y-1 text-sm">
                    {% for gpu in data.gpus %}
                    <li>{{ gpu.name }} - {{ gpu.memory_mb }} MB - Driver {{ gpu.driver_version }}</li>
                    {% endfor %}
                </ul>
                {% else %}
                <p class="text-gray-500">No NVIDIA GPU detected</p>
                {% endif %}
            </div>
        </div>
    </div>
</div>
""",
}