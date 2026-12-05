"""One HTTP layer for every scholarly source.

The four legacy providers each grew their own ``_api_get``, their own retry loop
and their own idea of which failures were worth retrying. That duplication is the
single largest source of drift in the old codebase, so it lives here once.

Only stdlib — no ``requests``/``httpx`` dependency for what amounts to GET and POST.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from academia.core.errors import SourceError, UsageError
from academia.core.paths import contact_email

#: Timeouts, rate limits and server hiccups are worth another attempt.
#: Everything else (bad key, malformed query, 404) must fail fast rather than
#: burn three backoff sleeps on a deterministic error.
TRANSIENT_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})

#: Statuses that describe the *account*, not the query: a rejected key, an
#: exhausted plan, a rate limit that is a wall rather than a burst. Retrying
#: one of these is right for a single page and wrong for a run — repeating it
#: once per query spends the budget whose loss it is reporting. A caller that
#: finds this status must stop and say so, never record "no results".
ACCOUNT_STATUSES = frozenset({401, 402, 403, 429})

BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

#: The rest of what a browser sends. Several university sites — uakron.edu
#: among them — answer a request carrying nothing but a User-Agent with a 403,
#: and the same request with these added with a 200. The header set is the
#: signal, not any one header, so they are kept together and used together.
BROWSER_HEADERS = {
    "User-Agent": BROWSER_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
}

#: The only schemes a fetch may open: ``urlopen`` also honours ``file:`` and
#: ``ftp:``, so a scraped link reading ``file:///etc/passwd`` would otherwise be
#: read off the local disk and handed on as if a server had answered it.
WEB_SCHEMES = frozenset({"http", "https"})


def open_web(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    method: str | None = None,
    timeout: float,
):
    """``urlopen`` for an ``http(s)`` URL only; any other scheme raises ``UsageError``."""
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme not in WEB_SCHEMES:
        raise UsageError(
            f"refusing to open a {scheme or 'scheme-less'} URL: {url!r}",
            remedy="give a full http:// or https:// URL",
        )
    request = Request(url, data=data, headers=headers or {}, method=method)  # noqa: S310 -- scheme checked to http(s) above
    return urlopen(request, timeout=timeout)  # noqa: S310 -- scheme checked to http(s) above


def remedy_for(reason: str) -> str:
    """The action that gets past a source failure, keyed by its ``reason`` token."""
    if reason == "http_429":
        return "the source is rate limiting: wait a minute and rerun, or slow the run with --delay"
    if reason in ("http_401", "http_403"):
        return (
            "the source refused access: check its API key in .env "
            "(e.g. OPENALEX_API_KEY, S2_API_KEY, SCOPUS_API_KEY) or open the URL in a browser"
        )
    if reason == "http_404":
        return "the resource does not exist: check the identifier or URL"
    if reason.startswith("http_5") or reason in ("http_408", "http_425"):
        return "the source is failing on its side: rerun later"
    if reason.startswith("http_"):
        return "check the query or identifier the request was built from, then rerun"
    if reason.startswith(("network_error", "timeout")):
        return "check the network connection (VPN, proxy, firewall) and rerun"
    if reason.startswith("bad_url"):
        return "fix the URL: it must be a well-formed http:// or https:// address"
    if reason == "curl_unavailable":
        return "install curl and put it on PATH, or fetch the page in a browser"
    if reason.startswith("curl_"):
        return "rerun later, or fetch the URL in a browser and save the file by hand"
    if reason in ("non_json_response", "unexpected_json_shape"):
        return "the source answered with an unexpected page (outage or block): rerun later"
    return "rerun later; if it persists, fetch the URL in a browser to see what the source returns"


def _failure(reason: str, source: str, details: dict[str, Any] | None = None) -> SourceError:
    """A ``SourceError`` for ``reason`` carrying its remedy from :func:`remedy_for`."""
    return SourceError(reason, source, details, remedy=remedy_for(reason))


def polite_user_agent() -> str:
    """Identify ourselves to APIs with polite pools (OpenAlex, Crossref, ORCID)."""
    contact = contact_email()
    return f"cc-academia/0.1 (mailto:{contact})" if contact else "cc-academia/0.1"


def build_url(base: str, params: dict[str, Any]) -> str:
    """Encode query parameters, dropping empty ones."""
    clean = {k: v for k, v in params.items() if v not in (None, "", [])}
    if not clean:
        return base
    encoded = urllib.parse.urlencode(clean, quote_via=urllib.parse.quote)
    joiner = "&" if "?" in base else "?"
    return f"{base}{joiner}{encoded}"


def _request(
    url: str,
    source: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> tuple[str, str]:
    """Perform one request. Returns ``(body_text, content_type)``."""
    return _request_resolved(
        url, source, method=method, body=body, headers=headers, timeout=timeout
    )[:2]


def _request_resolved(
    url: str,
    source: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> tuple[str, str, str]:
    """As ``_request``, but also reports the URL actually served.

    Almost every open-access landing page is a ``doi.org`` link that redirects
    to a publisher. Callers that track which hosts are failing need the host
    that failed, not the redirector every one of them shares.
    """
    try:
        with open_web(url, data=body, method=method, headers=headers, timeout=timeout) as response:
            return (
                response.read().decode("utf-8", errors="replace"),
                response.headers.get("content-type", ""),
                getattr(response, "url", url) or url,
            )
    except HTTPError as exc:
        text = exc.read().decode("utf-8", errors="replace")
        raise _failure(
            f"http_{exc.code}", source, {"status": exc.code, "body": text[:500]}
        ) from exc
    except URLError as exc:
        raise _failure(f"network_error: {exc.reason}", source) from exc
    except (ValueError, UsageError) as exc:
        # A non-http(s) scheme ``open_web`` refused, or a URL urllib cannot parse.
        raise _failure(f"bad_url: {exc}", source) from exc
    except TimeoutError as exc:
        raise _failure("timeout", source) from exc
    except OSError as exc:
        # Everything the socket layer does that urllib does not wrap. A
        # connection reset mid-body (WinError 10054) arrives as a bare
        # ConnectionResetError: it is raised *after* urlopen has returned the
        # response object, so there is no URLError around it. Uncaught, it
        # escaped every caller's handling and took a whole enrich run down,
        # losing the work already done — an expensive way to lose one
        # unreachable host, which is all this ever is.
        #
        # URLError and TimeoutError are OSError subclasses, so this arm is
        # reached only by what the three above do not already claim.
        raise _failure(f"network_error: {exc}", source) from exc


def _parse_json(text: str, source: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _failure("non_json_response", source) from exc
    if not isinstance(data, dict):
        raise _failure("unexpected_json_shape", source)
    return data


def get_json(
    url: str,
    source: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> dict[str, Any]:
    merged = {"User-Agent": polite_user_agent(), "Accept": "application/json"}
    merged.update(headers or {})
    text, _ = _request(url, source, headers=merged, timeout=timeout)
    return _parse_json(text, source)


def get_text(
    url: str,
    source: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> str:
    """Fetch a page as text.

    Separate from ``get_json`` because a public homepage is HTML and is read by
    a regex, not a parser. Sends a browser user agent: several university CMSs
    answer an unrecognised agent with a consent interstitial containing no
    contact details.
    """
    return get_text_resolved(url, source, headers=headers, timeout=timeout)[0]


def get_text_resolved(
    url: str,
    source: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> tuple[str, str]:
    """Fetch a page as text, reporting ``(text, final_url)`` after redirects."""
    merged = dict(BROWSER_HEADERS)
    merged.update(headers or {})
    text, _, final = _request_resolved(url, source, headers=merged, timeout=timeout)
    return text, final


def get_body_resolved(
    url: str,
    source: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> tuple[bytes, str, str]:
    """Fetch a resource as raw bytes, reporting ``(body, content_type, final_url)``.

    Text callers decode with ``errors="replace"``, which is right for HTML and
    destroys a PDF. A paper's corresponding-author footnote lives in a PDF often
    enough that the bytes have to survive the trip.
    """
    merged = {**BROWSER_HEADERS, "Accept": "text/html,application/pdf,*/*"}
    merged.update(headers or {})
    try:
        with open_web(url, headers=merged, method="GET", timeout=timeout) as response:
            return (
                response.read(),
                response.headers.get("content-type", ""),
                getattr(response, "url", url) or url,
            )
    except HTTPError as exc:
        raise _failure(f"http_{exc.code}", source, {"status": exc.code}) from exc
    except URLError as exc:
        raise _failure(f"network_error: {exc.reason}", source) from exc
    except (ValueError, UsageError) as exc:
        # A non-http(s) scheme ``open_web`` refused, or a URL urllib cannot parse.
        raise _failure(f"bad_url: {exc}", source) from exc
    except TimeoutError as exc:
        raise _failure("timeout", source) from exc
    except OSError as exc:
        # Everything the socket layer does that urllib does not wrap. A
        # connection reset mid-body (WinError 10054) arrives as a bare
        # ConnectionResetError: it is raised *after* urlopen has returned the
        # response object, so there is no URLError around it. Uncaught, it
        # escaped every caller's handling and took a whole enrich run down,
        # losing the work already done — an expensive way to lose one
        # unreachable host, which is all this ever is.
        #
        # URLError and TimeoutError are OSError subclasses, so this arm is
        # reached only by what the three above do not already claim.
        raise _failure(f"network_error: {exc}", source) from exc


def get_body_via_curl(
    url: str,
    source: str,
    *,
    timeout: int = 30,
) -> tuple[bytes, str, str]:
    """Last-resort public GET for hosts that stall Python's TLS stack.

    The URL is passed as one argv item, never through a shell. Curl is already
    shipped by current Windows and is common on macOS/Linux; when absent this
    behaves like any unavailable transport rather than becoming a dependency.
    """
    executable = shutil.which("curl")
    if not executable:
        raise _failure("curl_unavailable", source)
    with TemporaryDirectory(prefix="academia-curl-") as temporary:
        target = Path(temporary) / "body"
        try:
            result = subprocess.run(
                [
                    executable,
                    "--location",
                    "--silent",
                    "--show-error",
                    "--max-time",
                    str(timeout),
                    "--user-agent",
                    BROWSER_USER_AGENT,
                    "--header",
                    "Accept: text/html,application/pdf,*/*",
                    "--output",
                    str(target),
                    "--write-out",
                    "%{json}",
                    url,
                ],
                capture_output=True,
                timeout=timeout + 5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise _failure("curl_failed", source) from exc
        if result.returncode or not target.is_file():
            detail = result.stderr.decode("utf-8", errors="replace")[:500]
            raise _failure("curl_failed", source, {"body": detail})
        try:
            metadata = json.loads(result.stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise _failure("curl_metadata_invalid", source) from exc
        return (
            target.read_bytes(),
            str(metadata.get("content_type") or ""),
            str(metadata.get("url_effective") or url),
        )


def post_json(
    url: str,
    payload: dict[str, Any],
    source: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> tuple[dict[str, Any], str]:
    """POST JSON, returning ``(parsed, raw_text)``.

    The raw text is handed back because some endpoints (IEEE) need to be inspected
    for bot checks before the payload can be trusted.
    """
    merged = {
        "User-Agent": polite_user_agent(),
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    merged.update(headers or {})
    text, _ = _request(
        url,
        source,
        method="POST",
        body=json.dumps(payload).encode("utf-8"),
        headers=merged,
        timeout=timeout,
    )
    return _parse_json(text, source), text


def post_json_list(
    url: str,
    payload: dict[str, Any],
    source: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> list[Any]:
    """POST JSON to an endpoint whose top-level response is an array."""
    merged = {
        "User-Agent": polite_user_agent(),
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    merged.update(headers or {})
    text, _ = _request(
        url,
        source,
        method="POST",
        body=json.dumps(payload).encode("utf-8"),
        headers=merged,
        timeout=timeout,
    )
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _failure("non_json_response", source) from exc
    if not isinstance(data, list):
        raise _failure("unexpected_json_shape", source)
    return data


def error_status(error: Exception) -> int | None:
    """The HTTP status a failure carries, when it has one.

    One parser for ``details["status"]``, shared by :func:`is_transient` and by
    the callers that need to tell a query problem from an account problem.
    """
    if not isinstance(error, SourceError):
        return None
    status = error.details.get("status")
    return status if isinstance(status, int) else None


def is_transient(error: Exception) -> bool:
    status = error_status(error)
    if status is not None:
        return status in TRANSIENT_STATUSES
    if isinstance(error, SourceError):
        return error.reason.startswith("network_error") or error.reason == "timeout"
    return isinstance(error, TimeoutError | ConnectionError)


def with_retries(fn, *args: Any, attempts: int = 3, base_delay: float = 1.0, **kwargs: Any) -> Any:
    """Call ``fn`` with exponential backoff on transient failures only."""
    attempts = max(1, attempts)
    for attempt in range(attempts):
        try:
            return fn(*args, **kwargs)
        except Exception as error:
            if attempt >= attempts - 1 or not is_transient(error):
                raise
            time.sleep(base_delay * (2**attempt))
    raise AssertionError("unreachable")
