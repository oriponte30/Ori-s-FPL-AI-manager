"""Which player-photo URL actually exists. The Premier League keeps photos under season-specific folders and a
player can be missing from the newest one. The old approach stacked every candidate as a CSS background, so the
transparent edges of one photo let the next photo show through ("a picture on another picture"). Here the first
URL that really exists is checked once (and remembered), so exactly one photo is ever drawn."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from . import config as C


_KNOWN: dict = {}                                         # code -> verified url (or None), filled by face_url
_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="faces")
_QUEUED: set = set()


@lru_cache(maxsize=8192)
def face_url(code) -> str | None:
    """Checked photo URL (blocks on the first lookup of a player; remembered afterwards)."""
    r = _resolve(code)
    _KNOWN[code] = r
    return r


def face_url_nowait(code) -> str | None:
    """Instant: the verified URL if we already know it, otherwise the first candidate while a background thread verifies it
    (so a long player grid never waits on the network)."""
    if code in _KNOWN:
        return _KNOWN[code]
    if code not in _QUEUED:
        _QUEUED.add(code)
        _POOL.submit(face_url, code)
    return C.FACE_URLS[0].format(code=code)


def prefetch(codes) -> None:
    """Verify many players' photos in the background (fire and forget)."""
    for c in dict.fromkeys(codes):
        if c is not None and c not in _KNOWN and c not in _QUEUED:
            _QUEUED.add(c)
            _POOL.submit(face_url, c)


def _resolve(code) -> str | None:
    """The first photo URL that exists for this player code, the first one if the network can't be checked, or None
    if every candidate is missing (the caller then shows a plain silhouette)."""
    import os
    import requests
    urls = [u.format(code=code) for u in C.FACE_URLS]
    if os.environ.get("FPL_NO_PHOTO_CHECK"):
        return urls[0]
    failures = 0
    for u in urls:
        try:
            r = requests.head(u, timeout=2.5, allow_redirects=True)
        except Exception:                                     # noqa: BLE001 - offline / blocked: don't guess wrong
            failures += 1
            continue
        if r.status_code == 200 and "image" in r.headers.get("content-type", "image"):
            return u
    return urls[0] if failures == len(urls) else None


def warm(codes) -> None:
    """Check many players in parallel before drawing them (a pitch or a grid), so the page isn't slowed down."""
    todo = [c for c in dict.fromkeys(codes) if c is not None]
    if len(todo) > 1:
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(face_url, todo))
