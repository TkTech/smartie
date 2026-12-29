.PHONY: help tests docs

help:
	@echo "make help    Show available targets"
	@echo "make tests   Run the tests in a Linux VM"
	@echo "make docs    Build HTML documentation in docs/_build/html"

tests:
	uv run pytest

docs:
	uv run --all-extras $(MAKE) -C docs clean html
