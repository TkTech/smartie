.PHONY: help lint tests docs

help:
	@echo "make help    Show available targets"
	@echo "make lint    Check code and formatting with Ruff and types with Pyrefly"
	@echo "make tests   Run the tests in a Linux VM"
	@echo "make docs    Build HTML documentation in docs/_build/html"

lint:
	uv run ruff check
	uv run ruff format --check
	uv run --all-extras --group vm pyrefly check

tests:
	uv run pytest

docs:
	uv run --all-extras $(MAKE) -C docs clean html SPHINXOPTS="-W"
