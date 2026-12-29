import time

from mods import logger
from mods import storage


GREEN_TIME_FILE = "greentime.json"
SAVE_INTERVAL_MS = 10 * 1000
# With an older price, or a longer pause between samples, nobody knows whether the position was green or red
MAX_GAP_MS = 60 * 1000

_trackingSince = 0
_lastSamples = {}
_lastSave = 0
_hasUnsaved = False


def load(account) -> None:
    global _trackingSince
    _trackingSince = int(time.time() * 1000)
    stored = storage.loadJson(GREEN_TIME_FILE, lambda data: (data["since"], data["times"]))

    if stored is None:
        _save(account)
    else:
        _trackingSince, account.greenTimes = stored


def sample(account) -> None:
    """Adds the time since the previous sample to green or red, for every position opened since tracking began."""
    global _lastSave, _hasUnsaved
    now = int(time.time() * 1000)

    for position in list(account.positions.values()):
        if position.openTime < _trackingSince or now - position.lastUpdate > MAX_GAP_MS:
            continue

        key = _buildKey(position.symbol, position.side, position.openTime // 1000)
        isNew = key not in account.greenTimes
        times = account.greenTimes.setdefault(key, {"greenMs": 0, "redMs": 0})
        elapsed = now - _lastSamples.get(key, position.openTime if isNew else now)
        _lastSamples[key] = now
        _hasUnsaved = True

        if 0 < elapsed <= MAX_GAP_MS:
            times["greenMs" if position.calculatePnl() >= 0 else "redMs"] += elapsed

    if _hasUnsaved and now - _lastSave >= SAVE_INTERVAL_MS:
        _save(account)
        _lastSave = now
        _hasUnsaved = False


def find(account, closedPosition) -> dict | None:
    # BingX gives a closed position a different positionId, so they are matched by opening time, which it rounds to seconds
    openSecond = closedPosition.openTime // 1000

    for second in (openSecond, openSecond + 1, openSecond - 1):
        times = account.greenTimes.get(_buildKey(closedPosition.symbol, closedPosition.side, second))

        if times is not None:
            return times

    return None


def _buildKey(symbol: str, side: str, openSecond: int) -> str:
    return f"{symbol}_{side}_{openSecond}"


def _save(account) -> None:
    try:
        storage.saveJson(GREEN_TIME_FILE, {"since": _trackingSince, "times": account.greenTimes})
    except OSError as exception:
        logger.error(f"Unable to save {GREEN_TIME_FILE}: {exception}")
