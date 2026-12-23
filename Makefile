PREFIX ?= $(HOME)/.local
BINDIR := $(PREFIX)/bin
APPSDIR := $(PREFIX)/share/applications
ICONDIR := $(PREFIX)/share/icons/hicolor/scalable/apps
SYSTEMDDIR := $(HOME)/.config/systemd/user

.PHONY: all build-helper install

all: build-helper

build-helper:
	@mkdir -p $(BINDIR)
	g++ -O2 -std=c++17 -fPIC -pthread \
		native/kde-win-snipper-capture.cpp \
		-o $(BINDIR)/kde-win-snipper-capture \
		$$(pkg-config --cflags --libs Qt6Core Qt6DBus Qt6Gui)

install: build-helper
	@mkdir -p $(BINDIR) $(APPSDIR) $(ICONDIR) $(SYSTEMDDIR)
	chmod +x bin/kde-win-snipper
	ln -sfn "$(CURDIR)/bin/kde-win-snipper" "$(BINDIR)/kde-win-snipper"
	cp -f assets/kde-win-snipper.svg "$(ICONDIR)/kde-win-snipper.svg"
	@echo "Installed kde-win-snipper to $(BINDIR)."
