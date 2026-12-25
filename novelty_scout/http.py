"""Small HTTP helper (standard library only) with retries and back-off."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__

UA = f"novelty-scout/{__version__} (literature search tool)"


class HTTPFail(Exception):
    pass


def get(url, params=None, headers=None, retries=4, timeout=40, binary=False, max_bytes=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    h = {"User-Agent": UA}
    h.update(headers or {})
    delay = 2.0
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=h)
            t0 = time.monotonic()
            with urllib.request.urlopen(req, timeout=timeout) as r:
                ctype = r.headers.get("Content-Type", "")
                chunks, size = [], 0
                while True:           # whole-request deadline: a server that trickles bytes can't hang us
                    c = r.read(65536)
                    if not c:
                        break
                    chunks.append(c)
                    size += len(c)
                    if max_bytes and size > max_bytes:
                        raise HTTPFail(f"file larger than {max_bytes // 1_000_000} MB")
                    if time.monotonic() - t0 > 3 * timeout:
                        raise HTTPFail("too slow (gave up)")
                data = b"".join(chunks)
            return (data, ctype) if binary else data.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                ra = e.headers.get("Retry-After") if e.headers else None
                time.sleep(float(ra) if ra and ra.isdigit() else delay)
                delay *= 2
                continue
            raise HTTPFail(f"HTTP {e.code}")
        except HTTPFail:
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt < retries - 1:
                time.sleep(delay)
                delay *= 2
                continue
            raise HTTPFail(f"{type(e).__name__}: {e}")


def get_json(url, params=None, headers=None, tries=3, **kw):
    """Retries a truncated or garbled body too (happens on large responses)."""
    for i in range(tries):
        try:
            return json.loads(get(url, params, headers, **kw))
        except ValueError as e:
            if i == tries - 1:
                raise HTTPFail(f"bad JSON from server ({e})")
            time.sleep(2 * (i + 1))


def send(method, url, body=None, headers=None, retries=4, timeout=40):
    """JSON request (POST/PUT). Returns (status, headers, parsed JSON or text). Respects Retry-After/Backoff."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    h = {"User-Agent": UA, "Content-Type": "application/json"}
    h.update(headers or {})
    delay = 2.0
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status, hdrs, raw = r.status, dict(r.headers), r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            status, hdrs = e.code, dict(e.headers or {})
            raw = e.read().decode("utf-8", "replace") if hasattr(e, "read") else ""
            if status in (429, 503) and attempt < retries - 1:
                ra = hdrs.get("Retry-After")
                time.sleep(float(ra) if ra and ra.isdigit() else delay)
                delay *= 2
                continue
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt < retries - 1:
                time.sleep(delay)
                delay *= 2
                continue
            raise HTTPFail(f"{type(e).__name__}: {e}")
        backoff = hdrs.get("Backoff")
        if backoff and backoff.isdigit():
            time.sleep(min(int(backoff), 120))
        try:
            return status, hdrs, json.loads(raw) if raw else None
        except ValueError:
            return status, hdrs, raw
    raise HTTPFail(f"HTTP {status}")
