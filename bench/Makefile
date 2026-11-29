iteration:
	cargo build --lib --release --locked
	uv run benchmark.py iteration-arm64.sqlite --encoder lastpng --preset 1 2 3 4 --workers 4 --overwrite
	uv run benchmark.py iteration-arm64.sqlite --encoder lastpng --preset 5 6 --workers 8 --repeats 1 --overwrite
