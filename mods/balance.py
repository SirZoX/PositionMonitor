import json
import os
import time
from datetime import datetime, timedelta

from mods import api
from mods.models import BalanceHistory


BALANCE_FILE = "balance.json"
ASSET = "USDT"
# BingX only serves the last 90 days; older movements survive only in the local file
FIRST_SYNC_DAYS = 88
# Re-reads the last day to catch movements BingX recorded late; tranId discards the repeated ones
OVERLAP_MS = 24 * 3600 * 1000


def load(account) -> None:
    if not os.path.exists(BALANCE_FILE):
        return

    try:
        with open(BALANCE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)

        account.balanceHistory = BalanceHistory(startBalance=data["startBalance"], movements=data["movements"])
    except Exception:
        # Set the unreadable file aside so the next sync does not overwrite it
        os.replace(BALANCE_FILE, f"{BALANCE_FILE}.bad")
        raise


def sync(account, isAnchoring: bool = False) -> None:
    """Adds the movements BingX has recorded since the last stored one; the charts are always built from the local file."""
    history = account.balanceHistory
    knownIds = {movement["tranId"] for movement in history.movements}
    fresh = [movement for movement in _fetchMovements(_syncStart(history)) if movement["tranId"] not in knownIds]
    movements = sorted(history.movements + fresh, key=lambda movement: movement["time"])
    startBalance = history.startBalance

    if isAnchoring:
        # The balance before the first movement is whatever makes the sum end at the current wallet balance
        startBalance = round(_walletBalance(account) - sum(movement["income"] for movement in movements), 4)

    if not fresh and startBalance == history.startBalance:
        return

    updated = BalanceHistory(startBalance=startBalance, movements=movements)
    _save(updated)
    account.balanceHistory = updated


def _syncStart(history: BalanceHistory) -> int:
    firstDay = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=FIRST_SYNC_DAYS)
    oldestStart = int(firstDay.timestamp() * 1000)

    if not history.movements:
        return oldestStart

    return max(history.movements[-1]["time"] - OVERLAP_MS, oldestStart)


def _fetchMovements(startTime: int) -> list:
    return [
        {
            "tranId": str(item["tranId"]),
            "time": int(item["time"]),
            "type": item["incomeType"],
            "symbol": item.get("symbol", ""),
            "income": float(item["income"])
        }
        for item in api.getIncome(startTime, int(time.time() * 1000)) if item.get("asset") == ASSET
    ]


def _walletBalance(account) -> float:
    return next(float(item["balance"]) for item in account.balances if item.get("asset") == ASSET)


def _save(history: BalanceHistory) -> None:
    # Written aside and swapped in, so an interrupted write never damages the stored history
    temporaryFile = f"{BALANCE_FILE}.tmp"

    with open(temporaryFile, "w", encoding="utf-8") as file:
        json.dump({"startBalance": history.startBalance, "movements": history.movements}, file, indent=2)

    os.replace(temporaryFile, BALANCE_FILE)
