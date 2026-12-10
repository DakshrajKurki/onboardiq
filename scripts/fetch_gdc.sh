#!/usr/bin/env bash
# Download the GDC data-harmonization benchmark (Magneto, PVLDB 2025) into bench_data/gdc.
set -euo pipefail
mkdir -p bench_data && cd bench_data
[ -d data-harmonization-benchmark ] || git clone --depth 1 https://github.com/VIDA-NYU/data-harmonization-benchmark
mkdir -p gdc && tar -xzf data-harmonization-benchmark/data_harmonization_benchmark/datasets/GDC_new.tar.gz -C gdc
echo "GDC tasks in bench_data/gdc/GDC_new — run: onboardiq bench-public bench_data/gdc/GDC_new"
