"""GET /api/us-strongest — US "Strongest 20" paper list. Read-only."""

import threading

from fastapi import APIRouter, HTTPException

from app.core import us_strongest

router = APIRouter()
_ranks_lock = threading.Lock()   # two open tabs must not start two 500-stock downloads


@router.get('/us-strongest')
def get_us_strongest():
    return us_strongest.view()


@router.get('/us-strongest/ranks')
def get_us_strongest_ranks():
    with _ranks_lock:
        try:
            return us_strongest.current_ranks()
        except Exception as e:
            raise HTTPException(status_code=503, detail=f'Ranks not available: {type(e).__name__}')
