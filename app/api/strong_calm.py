"""GET /api/strong-calm — Thai "Strong 10" paper list. Read-only."""

from fastapi import APIRouter

from app.core import strong_calm

router = APIRouter()


@router.get('/strong-calm')
def get_strong_calm():
    return strong_calm.view()
