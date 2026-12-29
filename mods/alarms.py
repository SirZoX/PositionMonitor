import json
import os
import threading
import time

from mods import logger
from mods import telegram

ALARMS_FILE = "alarms.json"

_alarms = {}
_lastPrices = {}
_lock = threading.Lock()

def loadAlarms() -> None:
    global _alarms
    if not os.path.exists(ALARMS_FILE):
        with _lock:
            _alarms = {}
        return
    with open(ALARMS_FILE, "r", encoding="utf-8") as file:
        data = json.load(file)
    with _lock:
        _alarms = data

def saveAlarms() -> None:
    with _lock:
        data = dict(_alarms)
    with open(ALARMS_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=2)

def getAlarms(positionId: str) -> list:
    with _lock:
        return list(_alarms.get(positionId, []))

def setAlarms(positionId: str, prices: list) -> None:
    with _lock:
        if prices:
            _alarms[positionId] = prices
        elif positionId in _alarms:
            del _alarms[positionId]
    saveAlarms()

def prune(openPositions: list) -> None:
    # Alarms belong to one single position: once it is closed they go with it, even if the app was not running
    openIds = {position.positionId for position in openPositions}
    with _lock:
        closedIds = [positionId for positionId in _alarms if positionId not in openIds]
        for positionId in closedIds:
            del _alarms[positionId]
    if closedIds:
        saveAlarms()
    for positionId in list(_lastPrices):
        if positionId not in openIds:
            _lastPrices.pop(positionId, None)

def startWorker() -> None:
    thread = threading.Thread(target=_workerLoop, daemon=True)
    thread.start()

def _workerLoop() -> None:
    while True:
        time.sleep(10)
        try:
            loadAlarms()
        except Exception as exception:
            logger.error(f"Unable to reload alarms: {exception}")

def _isPositive(position, alarmPrice: float) -> bool:
    if position.side == "LONG":
        return alarmPrice >= position.entryPrice
    return alarmPrice <= position.entryPrice

def checkAlarms(position, currentPrice: float) -> None:
    positionId = position.positionId
    # Kept up to date even without alarms, so a new one is never compared with an old price
    lastPrice = _lastPrices.get(positionId)
    _lastPrices[positionId] = currentPrice
    prices = getAlarms(positionId)
    if not prices or lastPrice is None:
        return
    triggeredPrices = [
        price for price in prices
        if (lastPrice < price <= currentPrice) or (lastPrice > price >= currentPrice)
    ]
    if not triggeredPrices:
        return
    for price in triggeredPrices:
        _notifyAlarm(position, price, currentPrice)
    remainingPrices = [price for price in prices if price not in triggeredPrices]
    setAlarms(positionId, remainingPrices)

def _notifyAlarm(position, alarmPrice: float, currentPrice: float) -> None:
    isPositive = _isPositive(position, alarmPrice)
    tag = "POSITIVE" if isPositive else "NEGATIVE"
    icon = "\U0001F7E2" if isPositive else "\U0001F534"
    message = f"{icon} Alarm {tag}: {position.symbol} {position.side} reached {alarmPrice:.4f} (current: {currentPrice:.4f})"
    logger.info(message)
    telegram.sendMessage(message)
