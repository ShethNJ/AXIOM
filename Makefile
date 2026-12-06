# Thin wrapper: every target calls tasks.py, so Windows users can run `python tasks.py <target>` instead.
PYTHON ?= python
ARGS ?=

.PHONY: setup check demo demo-verify mcp mcp-client bench-smoke report docs list

setup:
	$(PYTHON) tasks.py setup $(ARGS)

check:
	$(PYTHON) tasks.py check $(ARGS)

demo:
	$(PYTHON) tasks.py demo $(ARGS)

demo-verify:
	$(PYTHON) tasks.py demo-verify $(ARGS)

mcp:
	$(PYTHON) tasks.py mcp $(ARGS)

mcp-client:
	$(PYTHON) tasks.py mcp-client $(ARGS)

bench-smoke:
	$(PYTHON) tasks.py bench-smoke $(ARGS)

report:
	$(PYTHON) tasks.py report $(ARGS)

docs:
	$(PYTHON) tasks.py docs $(ARGS)

list:
	$(PYTHON) tasks.py list
