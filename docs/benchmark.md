### Ablation (test split)

| Configuration | Top-1 acc | Match precision | Match recall | Match F1 | NONE precision |
|---|---|---|---|---|---|
| 1 lexical only | 71.7% | 71.7% | 85.2% | 77.9% | – |
| 2 + semantic (embeddings) | 83.0% | 82.0% | 88.8% | 85.3% | 93.1% |
| 3 + value validators | 88.4% | 88.4% | 93.1% | 90.7% | 89.2% |
| 4 + global assignment | 93.9% | 95.6% | 94.6% | 95.1% | 85.5% |
| 5 + 1:N templates (full) | 95.1% | 97.1% | 96.0% | 96.5% | 85.5% |

### Full pipeline

- Files: 50 · columns scored: 658
- Top-1 mapping accuracy: **95.1%** · match precision 97.1% · recall 96.0%
- Auto-accepted: **74.8%** of columns at **98.8%** precision · ECE 0.013
- Header-row detection: 100.0%
- Typed cells correct end-to-end: 84.9% of 21,895 · parser accuracy where the column was mapped correctly: 98.3%
- Median time per file: 48.0 ms (CPU, no LLM)

### By schema

| Schema | Files | Top-1 acc | Auto-accept rate | Auto-accept precision | Header acc | End-to-end cells |
|---|---|---|---|---|---|---|
| crm_contacts | 16 | 95.8% | 70.5% | 100.0% | 100.0% | 81.6% |
| export_manifest | 18 | 93.4% | 77.7% | 96.8% | 100.0% | 91.6% |
| gst_invoice | 16 | 96.5% | 75.2% | 100.0% | 100.0% | 80.4% |

### Per-customer memory (second file from the same customer)

| | Top-1 acc | Auto-accept rate | Columns needing a human |
|---|---|---|---|
| Without memory | 95.1% | 74.8% | 25.2% |
| With memory | 99.4% | 99.4% | 0.6% |
