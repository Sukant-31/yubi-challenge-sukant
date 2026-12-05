IMAGE      ?= voiceaudit
DATA       ?= data/sample.jsonl
REPORT     ?= out/report.json
COMPOSE     = docker compose -p voiceaudit
# Tests get their own project, so they never touch the running stack's data.
TEST        = docker compose -p voiceaudit-test --profile test

.PHONY: run up submit down audit build test check-dashboard time-cold

# One command: fresh stack, send the data through API -> queue -> workers ->
# database, write the report. The stack stays up; `make down` removes it.
# "Fresh" deletes this project's own database volume from earlier runs.
run:
	$(COMPOSE) down --volumes --remove-orphans
	$(MAKE) --no-print-directory up submit

up:
	$(COMPOSE) build -q api
	$(COMPOSE) up -d --wait --wait-timeout 120 postgres redis api worker

# Send more data to the running stack. Input goes in on stdin and the report comes
# out on stdout, so no volume mounts are needed.
submit:
	@mkdir -p $(dir $(REPORT))
	$(COMPOSE) exec -T api python -m voiceaudit submit --input - < "$(DATA)" > "$(REPORT).tmp"
	@mv "$(REPORT).tmp" "$(REPORT)"
	@echo "Full report: $(REPORT)   API: http://127.0.0.1:$${API_PORT:-8000}/docs   Stop: make down"

down:
	$(COMPOSE) down --volumes --remove-orphans

# Offline audit in a single container: no database, no queue, no network.
audit: build
	@mkdir -p $(dir $(REPORT))
	docker run --rm -i --network none $(IMAGE) audit --input - < "$(DATA)" > "$(REPORT).tmp"
	@mv "$(REPORT).tmp" "$(REPORT)"
	@echo "Full report: $(REPORT)"

build:
	docker build -q --target runtime -t $(IMAGE) .

test:
	$(TEST) build -q test
	$(TEST) run --rm test; status=$$?; $(TEST) down --volumes --remove-orphans; exit $$status

# Optional: needs Node 22+ and Chrome on the host. Uses its own empty stack on
# port $(CHECK_PORT), so the data of a running stack is not touched.
CHECK_PORT ?= 8765
UI          = API_PORT=$(CHECK_PORT) docker compose -p voiceaudit-ui
check-dashboard:
	$(UI) down --volumes --remove-orphans
	$(UI) up -d --build --wait --wait-timeout 120 postgres redis api worker
	node tests/browser/check_dashboard.mjs http://127.0.0.1:$(CHECK_PORT) $(SCREENSHOT); \
	status=$$?; $(UI) down --volumes --remove-orphans; exit $$status

# Rebuild every layer without cache, then run. Base images are not re-pulled.
time-cold:
	@start=$$(date +%s.%N); \
	$(COMPOSE) down --volumes --remove-orphans && \
	$(COMPOSE) build --no-cache -q api && $(MAKE) --no-print-directory run && \
	awk -v a=$$start -v b=$$(date +%s.%N) 'BEGIN { printf "No-cache build + run: %.1f s\n", b - a }'
