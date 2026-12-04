IMAGE      ?= voiceaudit
TEST_IMAGE ?= voiceaudit-test

.PHONY: test
test:
	docker build -q --target test -t $(TEST_IMAGE) .
	docker run --rm --network none $(TEST_IMAGE)
