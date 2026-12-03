RESULTS_DIR ?= results
TRIALS ?= 5
MODES ?= docker:rootful,podman:rootful,podman:rootless

.PHONY: env-report bench-g1 bench-g2 bench-g3 bench-g4 bench-g5 bench-g6 bench-all demo demo-quick analyze clean

env-report:
	uv run python -m bench.cli env-report

bench-g1:
	uv run python -m bench.cli bench --group g1 --trials $(TRIALS) --modes $(MODES)

bench-g2:
	uv run python -m bench.cli bench --group g2 --trials $(TRIALS) --modes $(MODES)

bench-g3:
	uv run python -m bench.cli bench --group g3 --trials $(TRIALS) --modes $(MODES)

bench-g4:
	uv run python -m bench.cli bench --group g4 --trials $(TRIALS) --modes $(MODES)

bench-g5:
	uv run python -m bench.cli bench --group g5 --trials $(TRIALS) --modes $(MODES)

bench-g6:
	uv run python -m bench.cli bench --group g6 --trials $(TRIALS) --modes $(MODES)

bench-all:
	uv run python -m bench.cli bench --group all --trials $(TRIALS) --modes $(MODES)

# Short-time demonstration: real tools, reduced durations (minutes, not hours).
# Produces demo numbers for showing the procedure, not for the report.
demo:
	uv run python -m bench.cli demo --group all --trials 1 --modes $(MODES)

# Fastest useful demo: lifecycle + concurrency only, under a minute per arm.
demo-quick:
	uv run python -m bench.cli demo --group g2 --trials 1 --modes $(MODES)

analyze:
	uv run python -m bench.analyze --results $(RESULTS_DIR)

clean:
	rm -rf $(RESULTS_DIR)/raw $(RESULTS_DIR)/demo $(RESULTS_DIR)/*.csv
