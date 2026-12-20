.PHONY: install lint fast check verify test install-timer uninstall-timer install-launchd uninstall-launchd

install:
	uv sync
	@if [ "$$(git rev-parse --git-dir)" = "$$(git rev-parse --git-common-dir)" ]; then \
		uv run pre-commit install; \
		mkdir -p ~/.local/bin && ln -sf $(CURDIR)/.venv/bin/sentinel ~/.local/bin/sentinel; \
		echo "comando instalado: ~/.local/bin/sentinel"; \
	elif [ -f "$$(git rev-parse --git-common-dir)/hooks/pre-commit" ]; then \
		echo "worktree: the pre-commit hook is shared with the main checkout, not reinstalled"; \
	else \
		echo "worktree: no pre-commit hook yet, run make install in the main checkout" >&2; \
		exit 1; \
	fi

lint:
	uv run ruff check --fix
	uv run ruff format

fast:
	uv run ruff check
	uv run ruff format --check
	uv run mypy
	uv run lint-imports

check: fast test

verify: fast
	uv run pytest -q --cov --cov-report=term
	uv run bandit -q -c pyproject.toml -r src scripts
	uv run pip-audit
	uv run vulture
	# baseline: burn down. Five modules were already above the complexity limit when xenon was added.
	uv run xenon src scripts --max-absolute B --max-modules A --max-average A --exclude "src/sentinel/config.py,src/sentinel/channels/cli.py,src/sentinel/app/speed.py,src/sentinel/app/history.py,src/sentinel/app/report.py"

test:
	uv run pytest -q

install-timer:
	@test -f ~/.config/sentinel/config.toml || { echo "crie ~/.config/sentinel/config.toml antes (veja o README)" >&2; exit 1; }
	@test -x .venv/bin/sentinel || { echo "rode make install antes" >&2; exit 1; }
	mkdir -p ~/.config/systemd/user
	cp infra/systemd/*.timer ~/.config/systemd/user/
	for unit in sentinel sentinel-speedtest; do \
		sed 's#@REPO@#$(CURDIR)#' infra/systemd/$$unit.service > ~/.config/systemd/user/$$unit.service; \
	done
	systemctl --user daemon-reload
	systemctl --user enable --now sentinel.timer sentinel-speedtest.timer
	systemctl --user list-timers 'sentinel*' --no-pager

uninstall-timer:
	-systemctl --user disable --now sentinel.timer sentinel-speedtest.timer
	-systemctl --user stop sentinel.service sentinel-speedtest.service
	-systemctl --user reset-failed sentinel.service sentinel-speedtest.service
	rm -f ~/.config/systemd/user/sentinel.service ~/.config/systemd/user/sentinel.timer
	rm -f ~/.config/systemd/user/sentinel-speedtest.service ~/.config/systemd/user/sentinel-speedtest.timer
	systemctl --user daemon-reload

# macOS: the same schedule as the systemd timers, as launchd agents.
install-launchd:
	@test -f ~/.config/sentinel/config.toml || { echo "crie ~/.config/sentinel/config.toml antes (veja o README)" >&2; exit 1; }
	@test -x .venv/bin/sentinel || { echo "rode make install antes" >&2; exit 1; }
	mkdir -p ~/Library/LaunchAgents ~/Library/Logs
	for unit in com.eduviictor.sentinel com.eduviictor.sentinel-speedtest; do \
		sed -e "s#@REPO@#$(CURDIR)#g" -e "s#@HOME@#$$HOME#g" infra/launchd/$$unit.plist > ~/Library/LaunchAgents/$$unit.plist; \
		launchctl bootout gui/$$(id -u)/$$unit 2>/dev/null; \
		launchctl enable gui/$$(id -u)/$$unit; \
		launchctl bootstrap gui/$$(id -u) ~/Library/LaunchAgents/$$unit.plist; \
	done
	launchctl list | grep sentinel

uninstall-launchd:
	-for unit in com.eduviictor.sentinel com.eduviictor.sentinel-speedtest; do \
		launchctl bootout gui/$$(id -u)/$$unit; \
		launchctl disable gui/$$(id -u)/$$unit; \
	done
