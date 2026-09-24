"""One request, one computation.

The Issue Room asked `compute_week` eighteen times per page for the same
week, loaded the reference board seventy times, and read eight thousand
player rows -- because every helper opens its own `Storage()` and computes
what it needs, and a page is many helpers. None of them are wrong; they
are just not told they are on the same page.

This is that message. A Desk GET opens a scope; inside it, a decorated read
computes once per distinct argument and hands the same result back after
that. The site build opens one of its own for the same reason. Outside
a scope (scripts, tests that do not open one) nothing is cached and
nothing changes. Writes never open a scope: a
POST that changes intent and then reads it back must see its own write,
so only GET requests are memoised, and the scope ends with the request.

The cached object is the object; callers must treat what they get as
read-only, which every current caller already does.
"""
from __future__ import annotations

import functools
from contextvars import ContextVar, Token
from typing import Any, Callable

_memo: ContextVar[dict | None] = ContextVar("leaguepage_request_memo", default=None)

# Tests flip this to compare a memoised request with the same request
# computed cold. Never touched in production.
ENABLED = True


class NoKey(Exception):
    """Raised by a key function for arguments that must not be cached."""


def begin() -> Token:
    return _memo.set({} if ENABLED else None)


def end(token: Token) -> None:
    _memo.reset(token)


def active() -> bool:
    return _memo.get() is not None


def cached(key_fn: Callable[..., Any]):
    """Memoise `fn` for the rest of the current request scope.

    `key_fn(*args, **kwargs)` names what the result depends on: the
    database path, the league, the week -- never the Storage instance,
    which is different on every helper and the same database underneath.
    It raises NoKey to opt one call out.
    """
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            memo = _memo.get()
            if memo is None:
                return fn(*args, **kwargs)
            try:
                key = (fn.__module__, fn.__qualname__, key_fn(*args, **kwargs))
            except NoKey:
                return fn(*args, **kwargs)
            try:
                hash(key)
            except TypeError:
                return fn(*args, **kwargs)
            if key in memo:
                return memo[key]
            out = fn(*args, **kwargs)
            memo[key] = out
            return out
        return wrapper
    return deco


def db_of(storage) -> str:
    """The database as a key: one spelling of the path, so a relative and
    an absolute path to the same file are one entry, not a miss."""
    import os

    path = str(getattr(storage, "db_path", "") or "")
    return os.path.abspath(path) if path and path != ":memory:" else path
