.PHONY: start stop restart status

VENV := $(dir $(realpath $(firstword $(MAKEFILE_LIST))))).venv/bin/python

start:
	@$(VENV) -m gateway &
	@echo "Gateway started (PID: $$!)"

stop:
	@pkill -f "python3 -m gateway" || pkill -f "gateway.main" || true

restart:
	$(MAKE) stop
	sleep 1
	$(MAKE) start

status:
	@if pgrep -f "python3 -m gateway" > /dev/null || pgrep -f "gateway.main" > /dev/null; then \
		echo "Gateway is running"; \
	else \
		echo "Gateway is stopped"; \
	fi
