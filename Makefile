# gitea: what a publisher runs. The keel is `slipwai`; install it with `pip install slipwai`.
.DEFAULT_GOAL := check
CHANNEL ?= ../slipwai-index

.PHONY: check version release register
check: ## Run the conformance suite this package's kind is held to
	slipwai package check .

version: ## Cut a release: assemble changelog.d/ into CHANGELOG.md, write VERSION, delete the fragments
	slipwai package version .

release: check ## Build the release file and its index entry under dist/
	slipwai package release . --out dist

register: check ## Build it and write it into a channel checkout (CHANNEL=<directory>)
	slipwai package register . --channel $(CHANNEL)

.PHONY: test
test: ## Run this package's own tests: scripts/forge.py against its stand-in
	python3 -m unittest discover -s tests -v
