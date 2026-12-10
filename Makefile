.PHONY: install test bench bench-public web serve dev docker mcp

install:            ## Python package with every extra
	pip install -e ".[all]"

test:
	pytest -q

bench:              ## synthetic benchmark (dev calibration + held-out test)
	onboardiq bench --out-dir bench_out && cp bench_out/report.md docs/benchmark.md

bench-public:       ## GDC public benchmark
	./scripts/fetch_gdc.sh && onboardiq bench-public bench_data/gdc/GDC_new

web:                ## build the UI and bundle it into the Python package
	cd web && npm ci && npm run build && rm -rf ../src/onboardiq/web && cp -r out ../src/onboardiq/web

serve: web          ## UI + API on http://127.0.0.1:8000
	onboardiq serve

dev:                ## hot-reload UI on :3000 against the API on :8000
	(onboardiq serve --reload &) && cd web && NEXT_PUBLIC_API_BASE=http://localhost:8000 npm run dev

docker:
	docker build -t onboardiq . && docker run --rm -p 7860:7860 onboardiq

mcp:
	onboardiq mcp
