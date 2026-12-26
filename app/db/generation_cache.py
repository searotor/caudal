"""Results that stay valid until the next write of data of this process (``write_generation``).

A cached value is one object shared by every request and thread that asks for it: it must be
immutable (tuples, frozen dataclasses, ``read_only``) or only read by its callers."""

from __future__ import annotations

import threading
from collections.abc import Callable, Hashable
from types import MappingProxyType
from typing import Any

from app.db.engine import write_generation


def read_only(value: Any) -> Any:
    """``value`` with its dicts, lists and sets replaced by read-only ones, all the way down."""
    if isinstance(value, dict):
        return MappingProxyType({k: read_only(v) for k, v in value.items()})
    if isinstance(value, list | tuple):
        return tuple(read_only(v) for v in value)
    if isinstance(value, set):
        return frozenset(value)
    return value


class GenerationCache[K: Hashable, V]:
    """At most ``size`` values, all dropped by any write of data. The generation is read before
    the value is computed, so something written meanwhile leaves it unused. An exception is not
    kept. The values are shared between requests: callers must not change them."""

    def __init__(self, size: int = 64) -> None:
        self._size = size
        self._lock = threading.Lock()
        self._generation = -1
        self._values: dict[K, V] = {}

    def get(self, key: K, build: Callable[[], V]) -> V:
        generation = write_generation()
        with self._lock:
            if self._generation != generation:
                self._values.clear()
                self._generation = generation
            elif key in self._values:
                return self._values[key]
        value = build()
        with self._lock:
            if self._generation == generation == write_generation():
                if len(self._values) >= self._size:
                    self._values.pop(next(iter(self._values)))
                self._values[key] = value
        return value
