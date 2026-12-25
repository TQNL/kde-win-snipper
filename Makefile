PREFIX ?= $(HOME)/.local
BINDIR := $(PREFIX)/bin
LIBDIR := $(PREFIX)/lib/snippie
APPSDIR := $(PREFIX)/share/applications
ICONDIR := $(PREFIX)/share/icons/hicolor/scalable/apps
SYSTEMDDIR := $(HOME)/.config/systemd/user
FORCE ?= 0

.PHONY: all build-helper install install-system

all: build-helper

build-helper:
	@mkdir -p $(BINDIR)
	g++ -O2 -std=c++17 -fPIC -pthread \
		native/snippie-capture.cpp \
		-o $(BINDIR)/snippie-capture \
		$$(pkg-config --cflags --libs Qt6Core Qt6DBus Qt6Gui)

install:
	@if [ "$(FORCE)" != "1" ] && [ "$$(readlink "$(BINDIR)/snippie" 2>/dev/null || true)" = "/usr/local/bin/snippie" ]; then \
		echo "ERROR: $(BINDIR)/snippie points to system-wide /usr/local/bin/snippie." >&2; \
		echo "Run 'sudo make install-system' to update the system-wide install without split-brain (or pass FORCE=1 to override)." >&2; \
		exit 1; \
	fi
	@$(MAKE) build-helper PREFIX="$(PREFIX)"
	@mkdir -p $(BINDIR) $(APPSDIR) $(ICONDIR) $(SYSTEMDDIR)
	chmod +x bin/snippie
	ln -sfn "$(CURDIR)/bin/snippie" "$(BINDIR)/snippie"
	cp -f assets/snippie.svg "$(ICONDIR)/snippie.svg"
	@echo "Installed Snippie to $(BINDIR)."

install-system:
	@$(MAKE) _install-system-impl PREFIX=/usr/local

.PHONY: _install-system-impl
_install-system-impl: build-helper
	@mkdir -p $(LIBDIR)/src/snippie $(LIBDIR)/bin $(LIBDIR)/assets $(ICONDIR)
	rsync -a --delete --exclude='__pycache__' --exclude='*.pyc' src/snippie/ "$(LIBDIR)/src/snippie/"
	install -m 0755 bin/snippie "$(LIBDIR)/bin/snippie"
	install -m 0644 assets/snippie.svg "$(LIBDIR)/assets/snippie.svg"
	install -m 0644 assets/snippie.svg "$(ICONDIR)/snippie.svg"
	ln -sfn "$(LIBDIR)/bin/snippie" "$(BINDIR)/snippie"
	python3 -m compileall -q -f "$(LIBDIR)/src/snippie"
	@echo "Installed Snippie system-wide to $(LIBDIR) and $(BINDIR)."
