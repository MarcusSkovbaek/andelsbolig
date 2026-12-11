PY ?= python3

.PHONY: update test web collect match read validate build

update:
	$(PY) run.py --all

test:
	$(PY) run.py --test

web: build

collect match read validate build:
	$(PY) run.py --step $@
