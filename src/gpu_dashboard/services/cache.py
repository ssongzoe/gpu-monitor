import asyncio
import logging
import time

from gpu_dashboard.services.monitor import GPUMonitor


logger = logging.getLogger(__name__)


class GPUCache:
    def __init__(self, monitor: GPUMonitor):
        self.monitor = monitor
        self.poll_interval = monitor.config.poll_interval

        self._data: dict | None = None
        self._last_success: float | None = None
        self._task: asyncio.Task | None = None
        self._error: str | None = None

    @property
    def ready(self) -> bool:
        return self._data is not None

    def get(self) -> dict | None:
        if self._data is None:
            return None

        age = (
            time.monotonic() - self._last_success
            if self._last_success is not None
            else 0
        )

        return {
            **self._data,
            "stale": (
                self._error is not None
                or age > self.poll_interval * 2
            ),
            "age_seconds": round(age, 1),
            "refresh_error": self._error is not None,
        }

    async def refresh(self):
        try:
            data = await self.monitor.collect_all()

            self._data = data
            self._last_success = time.monotonic()
            self._error = None

            logger.info(
                "GPU data refreshed: %s",
                data["summary"],
            )

        except Exception as e:
            self._error = str(e)
            logger.exception("GPU refresh failed")

    async def _poll_loop(self):
        while True:
            started_at = time.monotonic()

            await self.refresh()

            elapsed = time.monotonic() - started_at

            await asyncio.sleep(
                max(0, self.poll_interval - elapsed)
            )

    async def start(self):
        if self._task is not None and not self._task.done():
            return

        self._task = asyncio.create_task(
            self._poll_loop()
        )

    async def stop(self):
        if self._task is None:
            return

        self._task.cancel()

        try:
            await self._task
        except asyncio.CancelledError:
            pass

        self._task = None
