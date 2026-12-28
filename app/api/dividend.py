"""GET /api/dividend — Thai "Dividend 20" paper list. Read-only."""

from fastapi import APIRouter

from app.core import dividend

router = APIRouter()


@router.get('/dividend')
def get_dividend():
    return dividend.view()
