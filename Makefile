IMAGE      ?= voiceaudit
TEST_IMAGE ?= voiceaudit-test
DATA       ?= data/sample.jsonl
REPORT     ?= out/report.json

.PHONY: run build test time-cold

# Input goes in on stdin and the report comes out on stdout, so no volume mounts
# (and no file-permission or SELinux surprises) are needed.
run: build
	@mkdir -p $(dir $(REPORT))
	docker run --rm -i --network none $(IMAGE) audit --input - < "$(DATA)" > "$(REPORT).tmp"
	@mv "$(REPORT).tmp" "$(REPORT)"
	@echo "Full report: $(REPORT)"

build:
	docker build -q -t $(IMAGE) .

test:
	docker build -q --target test -t $(TEST_IMAGE) .
	docker run --rm --network none $(TEST_IMAGE)

# Rebuild every layer without cache, then run. The base image is not re-pulled.
time-cold:
	@start=$$(date +%s.%N); \
	docker build --no-cache -q -t $(IMAGE) . && $(MAKE) --no-print-directory run && \
	awk -v a=$$start -v b=$$(date +%s.%N) 'BEGIN { printf "No-cache build + run: %.1f s\n", b - a }'
