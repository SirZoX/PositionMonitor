import os
import sys
from datetime import datetime
from typing import Callable, Optional

_log_callback: Optional[Callable[[str], None]] = None

def setLogCallback(callback: Callable[[str], None]) -> None:
    global _log_callback
    _log_callback = callback

def _log(message: str) -> None:
    timestamp = datetime.now().strftime("[%d.%m.%Y %H:%M:%S]")
    formatted = f"{timestamp} {message}"
    if _log_callback:
        _log_callback(formatted)
    else:
        print(formatted)

def info(message: str) -> None:
    _log(message)

def debug(message: str) -> None:
    _log(f"[DEBUG] {message}")

def error(message: str) -> None:
    _log(f"[ERROR] {message}")

def clearScreen() -> None:
    os.system("cls" if os.name == "nt" else "clear")

def printAccount(account) -> None:
    clearScreen()
    separator = "-" * 108
    _log(separator)
    _log(
        f'{"Symbol":<14}'
        f'{"Side":<8}'
        f'{"Qty":>10}'
        f'{"Entry":>12}'
        f'{"Bid":>12}'
        f'{"Ask":>12}'
        f'{"PnL":>12}'
        f'{"ROI":>10}'
        f'{"Lev":>6}'
        f'{"TP":>5}'
        f'{"SL":>5}'
    )
    _log(separator)
    positions = sorted(
        account.positions.values(),
        key=lambda position: (position.symbol, position.side)
    )
    if len(positions) == 0:
        _log("No open positions.")
    for position in positions:
        pnl = position.calculatePnl()
        roi = position.calculateRoi()
        _log(
            f'{position.symbol:<14}'
            f'{position.side:<8}'
            f'{position.quantity:>10.4f}'
            f'{position.entryPrice:>12.4f}'
            f'{position.bid:>12.4f}'
            f'{position.ask:>12.4f}'
            f'{pnl:>12.2f}'
            f'{roi:>9.2f}%'
            f'{position.leverage:>6}'
            f'{len(position.takeProfitOrders):>5}'
            f'{len(position.stopLossOrders):>5}'
        )
    _log(separator)
    _log(f"Updated: {datetime.now().strftime('%H:%M:%S')}")
