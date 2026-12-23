PYTHON ?= python3
NAMESPACE := akamai_ddi
NAME := omniddi
COLLECTION := $(NAMESPACE)-$(NAME)
VERSION := $(shell tr -d ' \t\r\n' < VERSION)
DIST_DIR := dist
ARCHIVE := $(DIST_DIR)/$(COLLECTION)-$(VERSION).tar.gz
SUMS := $(DIST_DIR)/$(COLLECTION)_$(VERSION)_SHA256SUMS
SANITY_ROOT := $(abspath $(or $(RUNNER_TEMP),/tmp))/$(COLLECTION)-test-root-$(shell id -u)
SANITY_PYTHON ?= 3.13
GITLEAKS_VERSION ?= v8.30.1
SHELL_SCRIPTS := $(wildcard .github/scripts/*.sh tests/release/*.sh tests/sanity/*.sh)

.DEFAULT_GOAL := build

.PHONY: build checksums print-version sanity units shellcheck test-release-scripts secrets-scan clean version-check release-notes changelog-date

build: version-check
	mkdir -p $(DIST_DIR)
	ansible-galaxy collection build --force --output-path $(DIST_DIR) .

checksums: build
	cd $(DIST_DIR) && shasum -a 256 $(notdir $(ARCHIVE)) > $(notdir $(SUMS))

print-version:
	@echo $(VERSION)

sanity:
	rm -rf $(SANITY_ROOT)
	mkdir -p $(SANITY_ROOT)/ansible_collections/$(NAMESPACE)/$(NAME)
	git ls-files -z --cached --others --exclude-standard | tar --null -cf - -T - | tar -xf - -C $(SANITY_ROOT)/ansible_collections/$(NAMESPACE)/$(NAME)
	cd $(SANITY_ROOT)/ansible_collections/$(NAMESPACE)/$(NAME) && ansible-test sanity --python $(SANITY_PYTHON) --color no

units:
	rm -rf $(SANITY_ROOT)
	mkdir -p $(SANITY_ROOT)/ansible_collections/$(NAMESPACE)/$(NAME)
	git ls-files -z --cached --others --exclude-standard | tar --null -cf - -T - | tar -xf - -C $(SANITY_ROOT)/ansible_collections/$(NAMESPACE)/$(NAME)
	cd $(SANITY_ROOT)/ansible_collections/$(NAMESPACE)/$(NAME) && ansible-test units --python $(SANITY_PYTHON) --color no

shellcheck:
	shellcheck --external-sources --source-path=SCRIPTDIR $(SHELL_SCRIPTS)

test-release-scripts:
	tests/release/run.sh

secrets-scan:
	docker run --rm -v "$(CURDIR):/repo" -w /repo ghcr.io/gitleaks/gitleaks:$(GITLEAKS_VERSION) git --redact --verbose --no-banner --exit-code 1 --log-opts=HEAD .

clean:
	rm -rf $(DIST_DIR)

version-check:
	@grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$$' VERSION || { echo "VERSION must hold one semantic version, got '$(VERSION)'" >&2; exit 1; }
	@grep -Eq '^version:[[:space:]]*["'"'"']?$(VERSION)["'"'"']?[[:space:]]*$$' galaxy.yml || { echo "galaxy.yml version does not match VERSION $(VERSION)" >&2; exit 1; }
	@grep -q '^COLLECTION_VERSION = "$(VERSION)"$$' plugins/module_utils/transport.py || { echo "COLLECTION_VERSION in plugins/module_utils/transport.py does not match VERSION $(VERSION)" >&2; exit 1; }
	@grep -q '^## $(VERSION) ' CHANGELOG.md || { echo "CHANGELOG.md has no '## $(VERSION)' section" >&2; exit 1; }
	@grep -Eq '^## $(subst .,\.,$(VERSION)) \((Unreleased|[0-9]{4}-[0-9]{2}-[0-9]{2})\)$$' CHANGELOG.md || { echo "CHANGELOG.md heading for $(VERSION) must end in (Unreleased) or (YYYY-MM-DD)" >&2; exit 1; }
	@test -z "$(TAG)" || test "$(TAG)" = "v$(VERSION)" || { echo "Tag $(TAG) does not match VERSION $(VERSION); expected v$(VERSION)" >&2; exit 1; }
	@test -z "$(TAG)" || ! grep -q '^## $(VERSION) (Unreleased)' CHANGELOG.md || { echo "CHANGELOG.md still marks $(VERSION) as Unreleased" >&2; exit 1; }

release-notes:
	@awk -v heading="## $(VERSION) " 'index($$0, "## ") == 1 { if (found) exit; found = (index($$0, heading) == 1); next } found' CHANGELOG.md | sed -e '/./,$$!d'

changelog-date:
	@grep -q '^## $(VERSION) (Unreleased)$$' CHANGELOG.md || { echo "CHANGELOG.md has no '## $(VERSION) (Unreleased)' heading to date" >&2; exit 1; }
	@sed -i.bak 's/^## $(VERSION) (Unreleased)$$/## $(VERSION) ($(shell date -u +%Y-%m-%d))/' CHANGELOG.md && rm CHANGELOG.md.bak
	@grep '^## $(VERSION) ' CHANGELOG.md
