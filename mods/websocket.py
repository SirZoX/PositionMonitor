import gzip
import json
import threading
import time

from websocket import WebSocketApp
from mods import logger


PRIVATE_HEARTBEAT_SECONDS = 30
PRIVATE_STALE_SECONDS = 90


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
                time.sleep(5)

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

        if data is None:
            return

        symbol = data.get("s")

        if symbol is None:
            return

        bid = float(data.get("b", 0))
        ask = float(data.get("a", 0))
        timestamp = int(time.time() * 1000)
        self.onTicker(symbol, bid, ask, timestamp)


class PrivateWebSocket:
    def __init__(self, config: dict, listenKey: str, onAccountUpdate, onOrderUpdate, onConnected=None):
        self.wsUrl = f'{config["wsPrivateUrl"]}?listenKey={listenKey}'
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
        threading.Thread(target=self.heartbeat, daemon=True).start()


    def heartbeat(self) -> None:
        # BingX never pings the private stream and drops it after ~10 idle minutes, so the client pings it.
        while self.running:
            time.sleep(PRIVATE_HEARTBEAT_SECONDS)

            if not self.connected or self.ws is None:
                continue

            if not self.isHealthy():
                # BingX answers every Ping, so silence means a dead link: force a reconnect
                logger.error("Private websocket stale, reconnecting.")
                self.ws.close()
                continue

            try:
                self.ws.send("Ping")
            except Exception:
                pass


    def isHealthy(self, now: float | None = None) -> bool:
        if now is None:
            now = time.time()

        return self.connected and now - self.lastMessageAt < PRIVATE_STALE_SECONDS


    def stop(self) -> None:
        self.running = False

        if self.ws is not None:
            self.ws.close()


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
                time.sleep(5)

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
        payload = json.loads(text)
        event = payload.get("e")

        if event == "ACCOUNT_UPDATE":
            self.onAccountUpdate()

        elif event == "ORDER_TRADE_UPDATE":
            self.onOrderUpdate()
