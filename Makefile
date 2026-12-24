PREFIX ?= $(HOME)/.local
BINDIR := $(PREFIX)/bin
LIBDIR := $(PREFIX)/lib/kde-win-snipper
APPSDIR := $(PREFIX)/share/applications
ICONDIR := $(PREFIX)/share/icons/hicolor/scalable/apps
SYSTEMDDIR := $(HOME)/.config/systemd/user
FORCE ?= 0

.PHONY: all build-helper install install-system

all: build-helper

build-helper:
	@mkdir -p $(BINDIR)
	g++ -O2 -std=c++17 -fPIC -pthread \
		native/kde-win-snipper-capture.cpp \
		-o $(BINDIR)/kde-win-snipper-capture \
		$$(pkg-config --cflags --libs Qt6Core Qt6DBus Qt6Gui)

install:
	@if [ "$(FORCE)" != "1" ] && [ "$$(readlink "$(BINDIR)/kde-win-snipper" 2>/dev/null || true)" = "/usr/local/bin/kde-win-snipper" ]; then \
		echo "ERROR: $(BINDIR)/kde-win-snipper points to system-wide /usr/local/bin/kde-win-snipper." >&2; \
		echo "Run 'sudo make install-system' to update the system-wide install without split-brain (or pass FORCE=1 to override)." >&2; \
		exit 1; \
	fi
	@$(MAKE) build-helper PREFIX="$(PREFIX)"
	@mkdir -p $(BINDIR) $(APPSDIR) $(ICONDIR) $(SYSTEMDDIR)
	chmod +x bin/kde-win-snipper
	ln -sfn "$(CURDIR)/bin/kde-win-snipper" "$(BINDIR)/kde-win-snipper"
	cp -f assets/kde-win-snipper.svg "$(ICONDIR)/kde-win-snipper.svg"
	@echo "Installed kde-win-snipper to $(BINDIR)."

install-system:
	@$(MAKE) _install-system-impl PREFIX=/usr/local

.PHONY: _install-system-impl
_install-system-impl: build-helper
	@mkdir -p $(LIBDIR)/src/kde_win_snipper $(LIBDIR)/bin $(LIBDIR)/assets $(ICONDIR)
	rsync -a --delete --exclude='__pycache__' --exclude='*.pyc' src/kde_win_snipper/ "$(LIBDIR)/src/kde_win_snipper/"
	install -m 0755 bin/kde-win-snipper "$(LIBDIR)/bin/kde-win-snipper"
	install -m 0644 assets/kde-win-snipper.svg "$(LIBDIR)/assets/kde-win-snipper.svg"
	install -m 0644 assets/kde-win-snipper.svg "$(ICONDIR)/kde-win-snipper.svg"
	ln -sfn "$(LIBDIR)/bin/kde-win-snipper" "$(BINDIR)/kde-win-snipper"
	python3 -m compileall -q -f "$(LIBDIR)/src/kde_win_snipper"
	@echo "Installed kde-win-snipper system-wide to $(LIBDIR) and $(BINDIR)."
