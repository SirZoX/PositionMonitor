import hashlib
import hmac
import time
import urllib.parse


class BingXAuth:
    def __init__(self, apiKey: str, secretKey: str, recvWindow: int = 5000):
        self.apiKey = apiKey
        self.secretKey = secretKey
        self.recvWindow = recvWindow

    def getTimestamp(self) -> int:
        return int(time.time() * 1000)

    def buildQueryString(self, params: dict | None = None) -> str:
        params = {} if params is None else dict(params)
        if "timestamp" not in params:
            params["timestamp"] = self.getTimestamp()

        if "recvWindow" not in params:
            params["recvWindow"] = self.recvWindow

        return urllib.parse.urlencode(sorted(params.items()))

    def sign(self, queryString: str) -> str:
        return hmac.new(
            self.secretKey.encode("utf-8"),
            queryString.encode("utf-8"),
            hashlib.sha256
        ).hexdigest()

    def buildSignedQuery(self, params: dict | None = None) -> str:
        queryString = self.buildQueryString(params)
        signature = self.sign(queryString)

        return f"{queryString}&signature={signature}"

    def getHeaders(self) -> dict:
        return {
            "X-BX-APIKEY": self.apiKey,
            "Content-Type": "application/json"
        }
