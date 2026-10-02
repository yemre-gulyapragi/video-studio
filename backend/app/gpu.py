"""Ekran kartı sırası. 6 GB'ta aynı anda tek motor çalışır; motor değişince öncekinin modelleri boşaltılır."""

import threading
from collections.abc import Callable
from contextlib import contextmanager

_lock = threading.Lock()
_holder: str | None = None
_releasers: dict[str, Callable[[], None]] = {}


def on_release(name: str, release: Callable[[], None]) -> None:
    _releasers[name] = release


def release_all() -> None:
    """Tüm motorların modellerini boşaltır (oyun açıldığında)."""
    global _holder
    with _lock:
        for release in _releasers.values():
            release()
        _holder = None


@contextmanager
def use(name: str):
    global _holder
    with _lock:
        if _holder != name:
            # Sahip bilinmiyorsa (uygulama yeni açıldı) ComfyUI önceki oturumdan model tutuyor olabilir.
            for other in [_holder] if _holder else list(_releasers):
                if other != name and other in _releasers:
                    _releasers[other]()
        _holder = name
        yield
