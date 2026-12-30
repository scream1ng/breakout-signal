"""Turn notifications on and off for one device."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import push

router = APIRouter()
KEY = r'^[A-Za-z0-9_-]+=*$'


class Keys(BaseModel):
    p256dh: str = Field(min_length=80, max_length=100, pattern=KEY)
    auth: str = Field(min_length=16, max_length=40, pattern=KEY)


class Device(BaseModel):
    endpoint: str = Field(max_length=1000)
    keys: Keys
    want: list[Literal['th', 'us', 'au', 'gold', 'btc']] | None = Field(None, min_length=1, max_length=5)


class Address(BaseModel):
    endpoint: str = Field(max_length=1000)


@router.get('/push/key')
def get_key():
    try:
        return {'key': push.public_key()}
    except Exception as e:
        raise HTTPException(503, 'Notifications are not available now') from e


@router.post('/push/on')
def turn_on(device: Device):
    try:
        return push.add(device.endpoint, device.keys.p256dh, device.keys.auth, device.want)
    except ValueError as e:
        raise HTTPException(400, 'Not a known notification service') from e
    except Exception as e:
        raise HTTPException(503, 'Notifications are not available now') from e


@router.post('/push/off')
def turn_off(address: Address):
    try:
        push.remove(address.endpoint)
    except Exception as e:
        raise HTTPException(503, 'Notifications are not available now') from e
    return {'off': True}
