import threading
import time

from mods import api
from mods import logger


DEBOUNCE_SECONDS = 0.3
ERROR_RETRY_SECONDS = 10
FALLBACK_POLL_SECONDS = 15


class CoalescedRefresher:
    """Runs refreshFn on its own thread: requests close together collapse into one call and calls never overlap."""

    def __init__(self, name: str, refreshFn, debounceSeconds: float = DEBOUNCE_SECONDS, errorRetrySeconds: float = ERROR_RETRY_SECONDS):
        self.name = name
        self.refreshFn = refreshFn
        self.debounceSeconds = debounceSeconds
        self.errorRetrySeconds = errorRetrySeconds
        self.pending = threading.Event()
        self.running = False

    def start(self) -> None:
        self.running = True
        threading.Thread(target=self.run, daemon=True).start()

    def stop(self) -> None:
        self.running = False
        self.pending.set()

    def request(self) -> None:
        self.pending.set()

    def run(self) -> None:
        while True:
            self.pending.wait()

            if not self.running:
                return

            time.sleep(self.debounceSeconds)
            self.pending.clear()

            try:
                self.refreshFn()
            except api.RateLimitError as exception:
                # Keep it pending and try once more when BingX lifts the limit
                self.pending.set()
                time.sleep(max(exception.retryAfter, api.remainingBlock()))
            except Exception as exception:
                logger.error(f"Unable to refresh {self.name}: {exception}")
                self.pending.set()
                time.sleep(self.errorRetrySeconds)


class FallbackPoller:
    """Polls the refreshers over REST, spaced out, only while the private websocket is unhealthy."""

    def __init__(self, isHealthy, refreshers: list, intervalSeconds: float = FALLBACK_POLL_SECONDS):
        self.isHealthy = isHealthy
        self.refreshers = refreshers
        self.intervalSeconds = intervalSeconds
        self.active = False
        self.lastPoll = 0.0

    def tick(self, now: float) -> None:
        if self.isHealthy(now):
            if self.active:
                self.active = False
                logger.info("Private websocket healthy again: REST fallback stopped.")
            return

        if not self.active:
            # Give a quick reconnect the chance to resync on its own before polling
            self.active = True
            self.lastPoll = now
            logger.error(f"Private websocket unhealthy: REST fallback every {self.intervalSeconds:.0f}s.")
            return

        if now - self.lastPoll >= self.intervalSeconds:
            self.lastPoll = now

            for refresher in self.refreshers:
                refresher.request()
