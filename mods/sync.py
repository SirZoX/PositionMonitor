import threading
import time

from mods import api
from mods import logger


DEBOUNCE_SECONDS = 0.3
ERROR_RETRY_SECONDS = 10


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


class Poller:
    """Runs action every intervalSeconds, the first time one interval after being created."""

    def __init__(self, action, intervalSeconds: float):
        self.action = action
        self.intervalSeconds = intervalSeconds
        self.lastRun = time.time()

    def tick(self, now: float) -> None:
        if now - self.lastRun >= self.intervalSeconds:
            self.lastRun = now
            self.action()
