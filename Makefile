SHELL := /bin/bash

PODMAN ?= podman
TEST_PYTHON ?= python3
ifeq ($(origin TEST_IMAGE), undefined)
TEST_IMAGE := $(DEV_REGISTRY)/drycc/api-test:$(CODENAME)
TEST_IMAGE_TARGET := podman-build-test
endif

SOURCES_ROOT ?= $(abspath $(CURDIR)/..)
REPOSITORY_NAME ?= $(notdir $(CURDIR))

RUN_TEST = $(PODMAN) run --rm -i --network=none \
	-e PYTHONDONTWRITEBYTECODE=1 \
	-v $(SOURCES_ROOT):/sources:Z -w /sources/$(REPOSITORY_NAME) \
	--entrypoint sh $(TEST_IMAGE) \
	-lc '. init-stack; $(TEST_PYTHON) "$$@"' sh

.PHONY: check-dev-env podman-build-test test-style test-unit test-chart test conformance test-e2e build clean

check-dev-env:
	@test -n "$(DEV_REGISTRY)" || { echo "DEV_REGISTRY must be set; no default is allowed" >&2; exit 2; }
	@test -n "$(CODENAME)" || { echo "CODENAME must be set; no default is allowed" >&2; exit 2; }

podman-build-test: check-dev-env
	$(PODMAN) build \
		--build-arg DEV_REGISTRY=$(DEV_REGISTRY) \
		--build-arg CODENAME=$(CODENAME) \
		-t $(TEST_IMAGE) -f Dockerfile.test .

test-style: $(TEST_IMAGE_TARGET)
	$(RUN_TEST) -m flake8 conformance tests
	bash -n _tests/api-e2e.sh _scripts/publish.sh
	helm lint --strict charts/api
	git diff --check

test-unit: $(TEST_IMAGE_TARGET)
	$(RUN_TEST) -m unittest discover -s tests -v

test-chart: $(TEST_IMAGE_TARGET)
	helm lint --strict charts/api
	helm template drycc-addons-api charts/api | $(RUN_TEST) -m conformance manifests --mode api --manifest -

conformance: $(TEST_IMAGE_TARGET)
	@test -n "$(PROVIDERS)" || { echo "PROVIDERS must contain name=class-directory entries" >&2; exit 2; }
	$(RUN_TEST) -m conformance sources $(foreach provider,$(PROVIDERS),--provider $(provider))

test: test-style test-unit test-chart

test-e2e:
	bash _tests/api-e2e.sh

build:
	@command -v helm >/dev/null || { echo "helm is required" >&2; exit 2; }
	@mkdir -p _dist
	@version="$${CHART_VERSION:-$$(helm show chart charts/api | awk '/^version:/ {print $$2}')}"; \
		test -n "$$version" || { echo "chart version is empty" >&2; exit 2; }; \
		helm package charts/api --version "$$version" --destination _dist

clean:
	rm -rf _dist
