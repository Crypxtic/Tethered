"""Tiny in-process event bus: the seam for features that react to account and
band activity without the core code knowing about them.

    from app import events

    @events.on("band.linked")
    def welcome(user_id: int, provider: str): ...

Events emitted today:
    user.signed_up      (user_id)
    user.onboarded      (user_id)
    band.linked         (user_id, provider)
    band.unlinked       (user_id)
    profile.updated     (user_id)

Planned consumers: group invites on sign-up, push/email notifications for
nudges and messages. If this outgrows one process, swap the body of `emit`
for a queue (Redis, SQS…) and keep the call sites.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Callable

log = logging.getLogger(__name__)
_handlers: dict[str, list[Callable]] = defaultdict(list)


def on(event: str):
    def register(fn: Callable) -> Callable:
        _handlers[event].append(fn)
        return fn
    return register


def emit(event: str, **payload) -> None:
    for fn in _handlers.get(event, []):
        try:
            fn(**payload)
        except Exception:  # a broken listener must never break sign-up or linking
            log.exception("event handler %s for %s failed", fn.__name__, event)
