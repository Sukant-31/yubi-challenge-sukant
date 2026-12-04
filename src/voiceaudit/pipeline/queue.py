"""Redis Stream used only to hand record ids to workers (at-least-once)."""

import redis

from voiceaudit.pipeline.config import Settings


class Queue:
    def __init__(self, settings: Settings, consumer: str = "api"):
        self.stream, self.group, self.consumer = settings.stream, settings.group, consumer
        self.client = redis.Redis.from_url(
            settings.redis_url, decode_responses=True, socket_timeout=10, socket_connect_timeout=3
        )

    def ensure_group(self) -> None:
        try:
            self.client.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def publish(self, record_ids: list[int]) -> None:
        pipe = self.client.pipeline(transaction=False)
        for record_id in record_ids:
            pipe.xadd(self.stream, {"id": record_id})
        pipe.execute()

    def take_over_stale(self, idle_ms: int, count: int) -> list[tuple[str, int]]:
        """Messages another consumer received but never acknowledged."""
        reply = self.client.xautoclaim(self.stream, self.group, self.consumer, idle_ms, "0-0", count=count)
        return self._messages(reply[1])

    def read_new(self, count: int, block_ms: int) -> list[tuple[str, int]]:
        reply = self.client.xreadgroup(self.group, self.consumer, {self.stream: ">"}, count=count, block=block_ms)
        return self._messages(reply[0][1]) if reply else []

    @staticmethod
    def _messages(entries) -> list[tuple[str, int]]:
        return [(message_id, int(fields["id"])) for message_id, fields in entries if fields]

    def done(self, message_id: str) -> None:
        pipe = self.client.pipeline()
        pipe.xack(self.stream, self.group, message_id)
        pipe.xdel(self.stream, message_id)  # so the length means "still outstanding"
        pipe.execute()

    def outstanding(self) -> int:
        return self.client.xlen(self.stream)
