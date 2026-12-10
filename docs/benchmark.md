### Ablation (test split)

| Configuration | Top-1 acc | Match precision | Match recall | Match F1 | NONE precision |
|---|---|---|---|---|---|
| 1 lexical only | 73.2% | 73.2% | 87.0% | 79.5% | – |
| 2 + semantic (embeddings) | 82.7% | 81.7% | 88.4% | 84.9% | 93.1% |
| 3 + value validators | 87.8% | 87.7% | 92.4% | 90.0% | 89.2% |
| 4 + global assignment | 93.3% | 94.9% | 94.2% | 94.6% | 85.2% |
| 5 + 1:N templates (full) | 94.5% | 96.4% | 95.7% | 96.0% | 85.2% |

### Full pipeline

- Files: 50 · columns scored: 658
- Top-1 mapping accuracy: **94.5%** · match precision 96.4% · recall 95.7%
- Auto-accepted: **76.6%** of columns at **98.8%** precision · ECE 0.022
- Header-row detection: 100.0%
- Typed cells correct end-to-end: 84.2% of 21,895 · parser accuracy where the column was mapped correctly: 98.3%
- Median time per file: 43.8 ms (CPU, no LLM)

### By schema

| Schema | Files | Top-1 acc | Auto-accept rate | Auto-accept precision | Header acc | End-to-end cells |
|---|---|---|---|---|---|---|
| crm_contacts | 16 | 95.8% | 70.5% | 100.0% | 100.0% | 81.6% |
| export_manifest | 18 | 93.4% | 76.9% | 96.8% | 100.0% | 91.6% |
| gst_invoice | 16 | 94.7% | 81.4% | 100.0% | 100.0% | 78.5% |

### Per-customer memory (second file from the same customer)

| | Top-1 acc | Auto-accept rate | Columns needing a human |
|---|---|---|---|
| Without memory | 94.5% | 76.6% | 23.4% |
| With memory | 99.4% | 99.4% | 0.6% |
