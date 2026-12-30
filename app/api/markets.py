"""The market accounts, the news calls and their record. Read-only, from the database."""

import os

from fastapi import APIRouter, HTTPException

from app.core import markets, news

router = APIRouter()
AI_LOG = os.path.join(os.path.dirname(__file__), '..', '..', 'AI_LOG.md')


@router.get('/markets')
def get_markets():
    return {m: markets.view(m) for m in markets.MARKETS}


@router.get('/news')
def get_news():
    return news.view()


@router.get('/signal-log')
def get_signal_log(market: str = '', limit: int = 100):
    return news.record(market.strip().lower(), limit)


@router.get('/market-chart/{market}/{code}')
def get_market_chart(market: str, code: str):
    """Daily prices of a stock on the page, or of gold and Bitcoin."""
    ticker = news.ASSETS[market]['ticker'] if market in ('gold', 'btc') else markets.shown(market).get(code) if market in markets.MARKETS else None
    if not ticker:
        raise HTTPException(404, 'Not on the page')
    try:
        last = (markets.load(market) or {}).get('last') if market in markets.MARKETS else ''
        return {'candles': markets.candles(ticker, last or '')}
    except Exception as e:
        raise HTTPException(503, 'Prices could not load') from e


@router.get('/market-moves/{market}')
def get_market_moves(market: str):
    """Day, 1 month, 3 months and strength of the stocks on the page."""
    if market not in markets.MARKETS:
        raise HTTPException(404, 'Not on the page')
    try:
        return markets.moves(market)
    except Exception as e:
        raise HTTPException(503, 'Prices could not load') from e


@router.get('/ai-log')
def get_ai_log():
    with open(AI_LOG, encoding='utf-8') as f:
        return {'text': f.read()}
