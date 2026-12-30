"""
order_book.py — live bids and offers from SETTRADE, only for filling practice orders
=====================================================================================
Reads the ten best bids and offers. It never sends an order.
"""

import threading

LEVELS = range(1, 11)


def _side(data: dict, name: str) -> list[tuple[float, int]]:
    """[(price, shares), ...], best price first."""
    rows = [(float(data.get(f'{name}_price{i}') or 0), int(data.get(f'{name}_volume{i}') or 0)) for i in LEVELS]
    return [(p, n) for p, n in rows if p > 0 and n > 0]


def read(symbols, wait: float = 45) -> dict[str, dict]:
    """{symbol: {'bid': [...], 'offer': [...]}} for every symbol that answers within `wait` seconds."""
    from app.core.settrade_client import get_realtime
    symbols, books, done = set(symbols), {}, threading.Event()

    def got(msg, symbol):
        data = msg.get('data')
        # Before the open and before the close there are only waiting orders, no real prices to trade at.
        if not msg.get('is_success') or not isinstance(data, dict) or {data.get('bid_flag'), data.get('ask_flag')} & {'ATO', 'ATC'}:
            return
        books[symbol] = {'bid': _side(data, 'bid'), 'offer': _side(data, 'ask')}
        if len(books) == len(symbols):
            done.set()

    live = get_realtime()
    try:
        for sub in [live.subscribe_bid_offer(s, on_message=got, args=(s,)) for s in symbols]:
            sub.start()
        done.wait(wait)
    finally:
        if live.call_backer:
            live.call_backer.stop()
    return dict(books)


def take(levels: list[tuple[float, int]], want: int, lot: int = 1) -> tuple[int, float]:
    """(shares, money) from trading `want` shares now, best price first. Fewer shares when there are not enough."""
    n, money = 0, 0.0
    for price, there in levels:
        part = min(want - n, there) // lot * lot
        n, money = n + part, money + part * price
    return n, money
