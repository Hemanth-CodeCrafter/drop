"""Validate disposable database targets before opening a connection."""

import os

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


def disposable_postgres_url(value: str | None, database: str, *, owner: str | None = None) -> URL:
    message = (
        f'Use a fresh local PostgreSQL database named {database} with '
        'postgresql+psycopg, a numeric loopback host, an explicit port and no URL query parameters.'
    )
    try:
        url = make_url(value or '')
    except (ArgumentError, ValueError):
        raise ValueError(message) from None
    # libpq can use PGHOSTADDR instead of the explicit hostname.
    if (
        url.drivername != 'postgresql+psycopg'
        or url.host not in ('127.0.0.1', '::1')
        or not url.port or not 1 <= url.port <= 65535
        or url.database != database or not url.username
        or (owner is not None and url.username != owner)
        or url.query
        or any(os.getenv(key) for key in ('PGHOSTADDR', 'PGSERVICE'))
    ):
        raise ValueError(message + ' Clear PGHOSTADDR and PGSERVICE if set.')
    return url
