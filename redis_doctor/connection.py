"""Connection handling: parse targets, connect, redact, enforce safety.

`SafeRedis` wraps a redis-py client and routes every command through
`safety.check_command` before execution, so no analyzer can issue an unsafe
command even by accident.
"""

from __future__ import annotations

import re
import ssl
from urllib.parse import ParseResult, parse_qs, unquote, urlparse

import redis

from . import safety
from .errors import ConnectionError as RDConnectionError
from .logging import register_secret
from .models.target import RedisTarget

_CERT_HINT = (
    "\nFor a private CA, pass --tls-ca-cert (in a URL: ?ssl_ca_certs=/path/ca.crt). "
    "To skip the check, pass --tls-insecure (in a URL: ?ssl_cert_reqs=none)."
)

_URL_PASSWORD = re.compile(r"(://[^:@/]*:).*@")
_URL_NO_HOST = re.compile(r"(://[^:@/\[]*:)(?!\d*(?:[/?#]|$))[^@]*$")  # user:password only
_URL_SECRET_PARAM = re.compile(r"([?&][^=&#]*(?:pass|pwd|auth|secret|token)[^=&#]*=)[^&#]*", re.I)
_ENCODE_HINT = "Write special characters in the password as %XX, for example / as %2F and # as %23."


def redact_url(url: str) -> str:
    """Mask the password in a raw URL, keeping the rest exactly as written."""
    url = _URL_SECRET_PARAM.sub(r"\1***", url)
    url = _URL_PASSWORD.sub(r"\1***@", url)
    return _URL_NO_HOST.sub(r"\1***", url)


def _split_url(url: str) -> ParseResult:
    """urlparse, refusing URLs where part of the password would be taken for something else.

    The errors never quote the URL, any part of it can be a piece of the password.
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        raise RDConnectionError(f"Invalid target URL. {_ENCODE_HINT}") from None
    before_value = parsed.query.split("=")[0]
    if parsed.scheme.lower() != "unix" and "@" in parsed.path + parsed.fragment + before_value:
        raise RDConnectionError(f"Invalid target URL. {_ENCODE_HINT}")
    return parsed


def _as_int(text: str, what: str) -> int:
    try:
        return int(text)
    except ValueError:
        raise RDConnectionError(f"Invalid {what} in target URL, it must be a number") from None


def parse_target(
    url: str | None = None,
    *,
    host: str | None = None,
    port: int | None = None,
    db: int | None = None,
    username: str | None = None,
    password: str | None = None,
    tls: bool = False,
    tls_ca_cert: str | None = None,
    tls_cert: str | None = None,
    tls_key: str | None = None,
    tls_insecure: bool = False,
    socket_timeout: float = 5.0,
    connect_timeout: float = 5.0,
) -> RedisTarget:
    """Build a RedisTarget from a URL and/or explicit flags. Flags override URL.

    TLS options can also be given in the URL, with redis-py's parameter names:
    ssl_ca_certs, ssl_certfile, ssl_keyfile and ssl_cert_reqs=none.
    """
    t = RedisTarget(
        socket_timeout=socket_timeout,
        connect_timeout=connect_timeout,
        tls=tls,
        tls_ca_cert=tls_ca_cert,
        tls_cert=tls_cert,
        tls_key=tls_key,
        tls_insecure=tls_insecure,
    )

    if url:
        if "://" not in url:
            url = f"redis://{url}"  # bare host:port
        parsed = _split_url(url)
        scheme = parsed.scheme.lower()
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        if scheme == "unix":
            t.socket_path = parsed.path or None
        elif scheme in ("redis", "rediss"):
            t.tls = tls or scheme == "rediss"
            if parsed.hostname:
                t.host = parsed.hostname
            try:
                url_port = parsed.port
            except ValueError:
                raise RDConnectionError(
                    "Invalid port in target URL, it must be a number up to 65535"
                ) from None
            if url_port:
                t.port = url_port
            if parsed.username:
                t.username = unquote(parsed.username)
            if parsed.password is not None:
                t.password = unquote(parsed.password)
            path = parsed.path.lstrip("/")
            if path:
                t.db = _as_int(path, "db")
        else:
            raise RDConnectionError(f"Unsupported scheme: {parsed.scheme!r}")
        if "db" in query:
            t.db = _as_int(query["db"], "db")
        t.tls_ca_cert = tls_ca_cert or query.get("ssl_ca_certs")
        t.tls_cert = tls_cert or query.get("ssl_certfile")
        t.tls_key = tls_key or query.get("ssl_keyfile")
        cert_reqs = query.get("ssl_cert_reqs", "required").lower()
        if cert_reqs not in ("none", "required"):
            raise RDConnectionError(
                f"Invalid ssl_cert_reqs in target URL: {cert_reqs!r} (use none or required)"
            )
        t.tls_insecure = tls_insecure or cert_reqs == "none"

    # Explicit flags take precedence.
    if host is not None:
        t.host = host
    if port is not None:
        t.port = port
    if db is not None:
        t.db = db
    if username is not None:
        t.username = username
    if password is not None:
        t.password = password

    t.has_password = bool(t.password)
    register_secret(t.password)
    return t


def _as_map(value):
    """A RESP2 map arrives as a flat [k, v, k, v] list; RESP3 already gives a dict."""
    if isinstance(value, (list, tuple)):
        return dict(zip(value[::2], value[1::2], strict=False))
    return value


def _as_maps(value):
    return [_as_map(v) for v in value or []]


def _function_stats(value):
    out = _as_map(value)
    if isinstance(out, dict):
        out = {k: _as_map(v) for k, v in out.items()}
        if isinstance(out.get("engines"), dict):
            out["engines"] = {k: _as_map(v) for k, v in out["engines"].items()}
    return out


def _function_list(value):
    libs = _as_maps(value)
    for lib in libs:
        if isinstance(lib, dict) and "functions" in lib:
            lib["functions"] = _as_maps(lib["functions"])
    return libs


# redis-py only parses these when called through its own helper methods, so on RESP2
# (the default before redis-py 8) the raw replies need normalizing here.
_NORMALIZERS = {
    ("XINFO", "STREAM"): _as_map,
    ("XINFO", "GROUPS"): _as_maps,
    ("XINFO", "CONSUMERS"): _as_maps,
    ("FUNCTION", "STATS"): _function_stats,
    ("FUNCTION", "LIST"): _function_list,
    ("SENTINEL", "MASTER"): _as_map,
    ("SENTINEL", "REPLICAS"): _as_maps,
    ("SENTINEL", "SLAVES"): _as_maps,
}


_NOT_UTF8 = re.compile("[\udc80-\udcff]")
_ESCAPED_BYTE = re.compile(r"\\x([89a-f][0-9a-f])")


class SafeRedis:
    """A redis-py client that refuses unsafe commands.

    Use `.execute(command, *args)` for guarded execution, or the convenience
    wrappers. `allow_write` defaults to False everywhere. `allow_expensive`
    unlocks full-value reads (the Explore tab's "unlock") and defaults to False.
    """

    def __init__(
        self,
        client: redis.Redis,
        target: RedisTarget,
        allow_write: bool = False,
        allow_expensive: bool = False,
    ):
        self.client = client
        self.target = target
        self.allow_write = allow_write
        self.allow_expensive = allow_expensive
        # Escaped text -> original bytes, so a key can be queried by the name we show.
        self._originals: dict[str, bytes] = {}

    def _readable(self, value):
        """Replace bytes that are not UTF-8 with \\xNN and remember the original."""
        if isinstance(value, str):
            if value.isascii() or not _NOT_UTF8.search(value):
                return value
            raw = value.encode("utf-8", "surrogateescape")
            text = raw.decode("utf-8", "backslashreplace")
            self._originals[text] = raw
            return text
        if isinstance(value, dict):
            return {self._readable(k): self._readable(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return type(value)(self._readable(v) for v in value)
        return value

    def _raw_args(self, args) -> list:
        return [self._originals.get(a, a) if isinstance(a, str) else a for a in args]

    def resolve_key(self, name: str) -> None:
        """Let a key typed or clicked by its escaped name be found on this connection."""
        if name in self._originals or not _ESCAPED_BYTE.search(name):
            return
        if self.execute("TYPE", name) == "none":  # no key is literally called this
            self._originals[name] = b"".join(
                bytes([int(part, 16)]) if i % 2 else part.encode()
                for i, part in enumerate(_ESCAPED_BYTE.split(name))
            )

    def execute(self, command: str, *args: object):
        safety.check_command(
            command, *args, allow_write=self.allow_write, allow_expensive=self.allow_expensive
        )
        reply = self._readable(self.client.execute_command(command, *self._raw_args(args)))
        normalize = _NORMALIZERS.get((command.upper(), str(args[0]).upper())) if args else None
        return normalize(reply) if normalize else reply

    def pipe(self, commands: list[tuple]) -> list:
        """Run many read commands in one pipeline. Each item is (cmd, *args).

        Every command is safety-checked first. Per-command errors are returned
        as exception objects in the result list (the pipeline does not abort).
        """
        for cmd, *args in commands:
            safety.check_command(
                cmd, *args, allow_write=self.allow_write, allow_expensive=self.allow_expensive
            )
        pipe = self.client.pipeline(transaction=False)
        for cmd, *args in commands:
            pipe.execute_command(cmd, *self._raw_args(args))
        return self._readable(pipe.execute(raise_on_error=False))

    def ping(self) -> bool:
        return bool(self.execute("PING"))

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass


def _build_kwargs(target: RedisTarget) -> dict:
    kwargs: dict = {
        "db": target.db,
        "username": target.username,
        "password": target.password,
        "socket_timeout": target.socket_timeout,
        "socket_connect_timeout": target.connect_timeout,
        "decode_responses": True,
        # Keys, values and slowlog arguments can hold arbitrary bytes.
        # SafeRedis turns the surrogates into readable text.
        "encoding_errors": "surrogateescape",
    }
    if target.socket_path:
        kwargs["unix_socket_path"] = target.socket_path
    else:
        kwargs["host"] = target.host
        kwargs["port"] = target.port
    if target.tls:
        kwargs["ssl"] = True
        kwargs["ssl_ca_certs"] = target.tls_ca_cert
        kwargs["ssl_certfile"] = target.tls_cert
        kwargs["ssl_keyfile"] = target.tls_key
        kwargs["ssl_cert_reqs"] = ssl.CERT_NONE if target.tls_insecure else ssl.CERT_REQUIRED
        # Older redis-py versions leave the host name unchecked unless told otherwise.
        kwargs["ssl_check_hostname"] = not target.tls_insecure
    return kwargs


def connect(
    target: RedisTarget, allow_write: bool = False, allow_expensive: bool = False
) -> SafeRedis:
    """Open a connection and verify it with PING. Raises RDConnectionError on failure."""
    client = redis.Redis(**_build_kwargs(target))
    safe = SafeRedis(client, target, allow_write=allow_write, allow_expensive=allow_expensive)
    try:
        safe.ping()
        return safe
    except redis.AuthenticationError as e:
        raise RDConnectionError(f"Authentication failed: {e}") from e
    except (redis.RedisError, OSError) as e:
        safe.close()
        hint = _CERT_HINT if "CERTIFICATE_VERIFY_FAILED" in str(e) else ""
        raise RDConnectionError(f"Could not connect to {target.redacted_url()}: {e}{hint}") from e
