import gzip
import json
import threading
import time
from datetime import datetime

from websocket import WebSocketApp
from mods import api
from mods import logger


PRIVATE_WATCHDOG_SECONDS = 10
PRIVATE_STALE_SECONDS = 30
RECONNECT_SECONDS = 5

_rawCallback = None


def setRawCallback(callback) -> None:
    global _rawCallback
    _rawCallback = callback


def emitRaw(source: str, text: str) -> None:
    if _rawCallback is not None:
        _rawCallback(f"{datetime.now().strftime('[%H:%M:%S]')} {source} {text}")


def decodePayload(message) -> str:
    if isinstance(message, bytes):

        try:
            return gzip.decompress(message).decode("utf-8")
        except OSError:
            return message.decode("utf-8")

    return message


class PublicWebSocket:
    def __init__(self, config: dict, onTicker):
        self.wsUrl = config["wsPublicUrl"]
        self.onTicker = onTicker
        self.ws = None
        self.running = False
        self.symbols = set()
        self.connected = False

    def start(self) -> None:
        self.running = True
        threading.Thread(target=self.run, daemon=True).start()

    def stop(self) -> None:
        self.running = False

        if self.ws is not None:
            self.ws.close()

    def updateSubscriptions(self, symbols: list) -> None:
        newSymbols = set(symbols)
        addedSymbols = newSymbols - self.symbols
        removedSymbols = self.symbols - newSymbols
        self.symbols = newSymbols

        if self.ws is None:
            return

        for symbol in addedSymbols:
            self.sendSubscription(symbol, "sub")

        for symbol in removedSymbols:
            self.sendSubscription(symbol, "unsub")

    def waitForConnection(self, timeoutSeconds: float = 10) -> None:

        startTime = time.time()

        while not self.connected:

            if time.time() - startTime > timeoutSeconds:
                raise Exception("Public websocket connection timeout")

            time.sleep(0.1)

    def sendSubscription(self, symbol: str, reqType: str) -> None:

        if self.ws is None:
            return

        message = {
            "id": f"{reqType}-{symbol}-{int(time.time() * 1000)}",
            "reqType": reqType,
            "dataType": f"{symbol}@bookTicker"
        }

        try:
            self.ws.send(json.dumps(message))
        except Exception:
            pass

    def run(self) -> None:

        while self.running:

            self.ws = WebSocketApp(
                self.wsUrl,
                on_open=self.onOpen,
                on_message=self.onMessage,
                on_error=self.onError,
                on_close=self.onClose
            )

            self.ws.run_forever(ping_interval=None)

            if self.running:
                time.sleep(RECONNECT_SECONDS)

    def onOpen(self, ws) -> None:
        self.connected = True
        logger.info("Public websocket connected.")
        for symbol in self.symbols:
            self.sendSubscription(symbol, "sub")

    def onClose(self, ws, code, message) -> None:
        self.connected = False
        logger.info("Public websocket disconnected.")

    def onError(self, ws, error) -> None:
        logger.error(f"Public websocket error: {error}")

    def onMessage(self, ws, message) -> None:

        text = decodePayload(message)
        if text == "Ping":
            ws.send("Pong")
            return

        payload = json.loads(text)
        data = payload.get("data")
        symbol = data.get("s") if isinstance(data, dict) else None

        if symbol is None:
            emitRaw("PUB", text)
            return

        quotes = ",".join(f'"{key}":"{data.get(key, "")}"' for key in ("b", "B", "a", "A"))
        emitRaw("PUB", f"| {symbol} | {quotes}")

        bid = float(data.get("b", 0))
        ask = float(data.get("a", 0))
        timestamp = int(time.time() * 1000)
        self.onTicker(symbol, bid, ask, timestamp)


class PrivateWebSocket:
    def __init__(self, config: dict, listenKey: str, onAccountUpdate, onOrderUpdate, onConnected=None):
        self.wsUrl = config["wsPrivateUrl"]
        self.listenKey = listenKey
        self.onAccountUpdate = onAccountUpdate
        self.onOrderUpdate = onOrderUpdate
        self.onConnected = onConnected
        self.ws = None
        self.running = False
        self.connected = False
        self.lastMessageAt = 0.0


    def start(self) -> None:
        self.running = True
        threading.Thread(target=self.run, daemon=True).start()
        threading.Thread(target=self.watchdog, daemon=True).start()


    def watchdog(self) -> None:
        while self.running:
            time.sleep(PRIVATE_WATCHDOG_SECONDS)

            if self.connected and self.ws is not None and not self.isHealthy():
                # The swap stream pings every 5s, so silence means a dead link: force a reconnect
                logger.error("Private websocket stale, reconnecting.")
                self.ws.close()


    def isHealthy(self) -> bool:
        return self.connected and time.time() - self.lastMessageAt < PRIVATE_STALE_SECONDS


    def stop(self) -> None:
        self.running = False

        if self.ws is not None:
            self.ws.close()


    def renewListenKey(self) -> None:
        listenKey = self.listenKey

        if listenKey is None:
            # Already reconnecting with a new one
            return

        try:
            api.keepAliveListenKey(listenKey)
        except api.RateLimitError as exception:
            # The key is still valid until the next attempt
            logger.error(f"Unable to renew ListenKey: {exception}")
        except Exception as exception:
            # BingX accepts an invalid key and keeps pinging, but never sends an event: only a new key brings them back
            logger.error(f"Unable to renew ListenKey, reconnecting with a new one: {exception}")
            self.ws.close()


    def run(self) -> None:
        while self.running:

            if self.listenKey is None:
                try:
                    self.listenKey = api.createListenKey()
                except Exception as exception:
                    logger.error(f"Unable to create ListenKey: {exception}")
                    time.sleep(max(RECONNECT_SECONDS, api.remainingBlock()))
                    continue

            self.ws = WebSocketApp(
                f"{self.wsUrl}?listenKey={self.listenKey}",
                on_open=self.onOpen,
                on_message=self.onMessage,
                on_error=self.onError,
                on_close=self.onClose
            )

            self.ws.run_forever(ping_interval=None)
            # Whatever ended the connection, the next one asks BingX for a valid key
            self.listenKey = None

            if self.running:
                time.sleep(RECONNECT_SECONDS)

    def waitForConnection(self, timeoutSeconds: float = 10) -> None:
        startTime = time.time()

        while not self.connected:
            if time.time() - startTime > timeoutSeconds:
                raise Exception("Private websocket connection timeout")
            time.sleep(0.1)


    def onOpen(self, ws) -> None:
        self.lastMessageAt = time.time()
        self.connected = True
        logger.info("Private websocket connected.")

        if self.onConnected is not None:
            self.onConnected()

    def onClose(self, ws, code, message) -> None:
        self.connected = False
        logger.info("Private websocket disconnected.")

    def onError(self, ws, error) -> None:
        logger.error(f"Private websocket error: {error}")


    def onMessage(self, ws, message) -> None:
        self.lastMessageAt = time.time()
        text = decodePayload(message)
        if text == "Ping":
            ws.send("Pong")
            return
        emitRaw("PRIV", text)
        payload = json.loads(text)
        event = payload.get("e")

        if event == "ACCOUNT_UPDATE":
            self.onAccountUpdate()

        elif event == "ORDER_TRADE_UPDATE":
            self.onOrderUpdate()

        elif event == "listenKeyExpired":
            logger.error("ListenKey expired, reconnecting with a new one.")
            ws.close()
