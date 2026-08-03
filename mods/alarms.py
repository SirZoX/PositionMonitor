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

def getAlarms(positionKey: str) -> list:
    with _lock:
        return list(_alarms.get(positionKey, []))

def setAlarms(positionKey: str, prices: list) -> None:
    with _lock:
        if prices:
            _alarms[positionKey] = prices
        elif positionKey in _alarms:
            del _alarms[positionKey]
    saveAlarms()

def removePosition(positionKey: str) -> None:
    with _lock:
        existed = positionKey in _alarms
        if existed:
            del _alarms[positionKey]
    if existed:
        saveAlarms()
    _lastPrices.pop(positionKey, None)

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
    positionKey = position.positionKey()
    prices = getAlarms(positionKey)
    if not prices:
        return
    lastPrice = _lastPrices.get(positionKey)
    _lastPrices[positionKey] = currentPrice
    if lastPrice is None:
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
    setAlarms(positionKey, remainingPrices)

def _notifyAlarm(position, alarmPrice: float, currentPrice: float) -> None:
    isPositive = _isPositive(position, alarmPrice)
    tag = "POSITIVE" if isPositive else "NEGATIVE"
    icon = "\U0001F7E2" if isPositive else "\U0001F534"
    message = f"{icon} Alarm {tag}: {position.symbol} {position.side} reached {alarmPrice:.4f} (current: {currentPrice:.4f})"
    logger.info(message)
    telegram.sendMessage(message)
