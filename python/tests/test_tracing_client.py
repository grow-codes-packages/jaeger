"""Client-bound tracing entry points on a closed client fail with CANCELLED (SPEC 2.4).

A service's ``client.init_tracing`` / ``client.remote_sampler`` do no request of their own, so the
transport cannot reject them; they follow the pattern in ``client.py``: ``ensure_open`` first,
then ``register(..., operation=...)`` so ``close()`` shuts the handle down. Never ``ConfigError``.
"""

from __future__ import annotations

import re

import pytest

import grow_jaeger as sdk
from _support import make_config
from grow_jaeger.testing import init_memory_tracing

OP = "jaeger.init_tracing"
CLOSED = rf"^{re.escape(OP)}: client is closed"


def _start(resources: sdk.ResourceRegistry, created: list[sdk.TracingHandle]) -> sdk.TracingHandle:
    resources.ensure_open(OP)
    handle, _, _ = init_memory_tracing("closed-client-svc")
    created.append(handle)
    resources.register(handle.shutdown, operation=OP)
    return handle


class TracingClient(sdk.JaegerClient):
    """The skeleton client plus an ``init_tracing``-style entry point (as services add one)."""

    def __init__(self, config: sdk.JaegerConfig) -> None:
        super().__init__(config)
        self.created: list[sdk.TracingHandle] = []

    def start_memory_tracing(self) -> sdk.TracingHandle:
        return _start(self.resources, self.created)


class AsyncTracingClient(sdk.AsyncJaegerClient):
    def __init__(self, config: sdk.JaegerConfig) -> None:
        super().__init__(config)
        self.created: list[sdk.TracingHandle] = []

    def start_memory_tracing(self) -> sdk.TracingHandle:
        return _start(self.resources, self.created)


def test_init_tracing_is_shut_down_by_close() -> None:
    c = TracingClient(make_config("http://127.0.0.1:9"))
    handle = c.start_memory_tracing()
    assert not handle.is_shut_down
    c.close()
    assert handle.is_shut_down


def test_init_tracing_on_closed_client_is_cancelled() -> None:
    c = TracingClient(make_config("http://127.0.0.1:9"))
    c.close()
    with pytest.raises(sdk.CancelledError, match=CLOSED) as info:
        c.start_memory_tracing()
    assert info.value.code == sdk.ErrorCode.CANCELLED
    assert not isinstance(info.value, sdk.ConfigError)
    assert c.created == []  # nothing started


def test_init_tracing_racing_close_never_leaks_a_handle(monkeypatch: pytest.MonkeyPatch) -> None:
    c = TracingClient(make_config("http://127.0.0.1:9"))
    monkeypatch.setattr(c.resources, "ensure_open", lambda _op: None)  # close() wins the race
    c.close()
    with pytest.raises(sdk.CancelledError, match=CLOSED):
        c.start_memory_tracing()
    assert [h.is_shut_down for h in c.created] == [True]


async def test_async_init_tracing_on_closed_client_is_cancelled() -> None:
    c = AsyncTracingClient(make_config("http://127.0.0.1:9"))
    handle = c.start_memory_tracing()
    await c.aclose()
    assert handle.is_shut_down
    with pytest.raises(sdk.CancelledError, match=CLOSED):
        c.start_memory_tracing()
    assert c.created == [handle]
