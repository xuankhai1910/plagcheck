"""Queries and writes of the service tables (ARCHITECTURE.md §7)."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from plagcheck.service.db.models import ApiClient

KEY_BYTES = 32  # secrets.token_urlsafe: 43 characters


def hash_api_key(key: str) -> str:
    """``api_clients.key_hash``: sha256 hex of the key (keys are random, no salt needed)."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def new_secret() -> str:
    return secrets.token_urlsafe(KEY_BYTES)


@dataclass(frozen=True, slots=True)
class NewClient:
    id: int
    name: str
    api_key: str  # shown once: only its hash is stored
    webhook_secret: str | None


class ClientExistsError(Exception):
    """An API client of that name already exists."""


def create_client(
    session: Session,
    name: str,
    *,
    api_key: str | None = None,
    webhook_url: str | None = None,
    webhook_secret: str | None = None,
) -> NewClient:
    """Add an API client; a missing key (or secret, when a URL is given) is generated."""
    if session.scalar(select(ApiClient.id).where(ApiClient.name == name)) is not None:
        raise ClientExistsError(name)
    key = api_key or new_secret()
    secret = webhook_secret or (new_secret() if webhook_url else None)
    client = ApiClient(
        name=name, key_hash=hash_api_key(key), webhook_url=webhook_url, webhook_secret=secret
    )
    session.add(client)
    session.flush()
    return NewClient(id=client.id, name=name, api_key=key, webhook_secret=secret)


def client_by_key(session: Session, key: str) -> ApiClient | None:
    return session.scalar(select(ApiClient).where(ApiClient.key_hash == hash_api_key(key)))
