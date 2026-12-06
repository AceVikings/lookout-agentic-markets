"""Fetch explicitly authorized public feeds from the trusted worker."""

import http.client
import ipaddress
import json
import re
import socket
import ssl
from datetime import datetime, timezone
from time import monotonic
from urllib.parse import urlsplit, urlunsplit
from xml.etree import ElementTree

from fastapi import HTTPException
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .store import AgentPublicFeed


WATCH = re.compile(r"watch (?:a )?public (rss|json) feed (\S+)", re.I)
STOP = re.compile(r"stop watching (?:the )?(?:public )?feed[.!]?", re.I)
MAX_BYTES = 131072


def public_url(url):
    if len(url) > 1024 or not url.isascii() or re.search(r"[\x00-\x20\x7f\\]", url):
        raise ValueError("Enter a valid public HTTPS feed URL.")
    parsed = urlsplit(url)
    host = parsed.hostname
    if (parsed.scheme != "https" or not host or "." not in host or parsed.port not in (None, 443)
            or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,252}[a-z0-9]", host)):
        raise ValueError("Use a public HTTPS feed URL without credentials, query parameters, or a nonstandard port.")
    return urlunsplit(("https", host, parsed.path or "/", "", ""))


def update_public_feed(db, agent_id, instruction):
    if STOP.fullmatch(instruction):
        db.execute(delete(AgentPublicFeed).where(AgentPublicFeed.agent_id == agent_id))
    elif match := WATCH.fullmatch(instruction):
        try:
            url = public_url(match[2])
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        values = {"kind": match[1].lower(), "url": url}
        insert = postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
        db.execute(insert(AgentPublicFeed).values(agent_id=agent_id, **values)
                   .on_conflict_do_update(index_elements=["agent_id"], set_=values))


def public_ips(host):
    addresses = list(dict.fromkeys(info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)))
    if not addresses:
        raise ValueError("The feed hostname did not resolve.")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback:
            raise ValueError("The feed must resolve exclusively to public addresses.")
    return addresses


def fetch_public_document(url, accept):
    parsed = urlsplit(public_url(url))
    host = parsed.hostname
    tls = ssl.create_default_context()
    last_error = None
    deadline = monotonic() + 12
    for address in public_ips(host)[:3]:
        timeout = min(4, deadline - monotonic())
        if timeout <= 0:
            break
        connection = http.client.HTTPSConnection(host, timeout=4, context=tls)
        try:
            with socket.create_connection((address, 443), timeout=timeout) as raw:
                secure = tls.wrap_socket(raw, server_hostname=host)
                connection.sock = secure
                connection.request("GET", parsed.path, headers={"Accept": accept, "User-Agent": "Lookout-public-feed"})
                with connection.getresponse() as response:
                    if response.status != 200 or response.getheader("Content-Encoding") not in (None, "identity"):
                        raise ValueError("The feed did not return a direct, uncompressed response.")
                    data = bytearray()
                    while len(data) <= MAX_BYTES:
                        remaining = deadline - monotonic()
                        if remaining <= 0:
                            raise TimeoutError("The feed response exceeded its time limit.")
                        secure.settimeout(min(4, remaining))
                        chunk = response.read1(min(8192, MAX_BYTES + 1 - len(data)))
                        if not chunk:
                            break
                        data.extend(chunk)
                if len(data) > MAX_BYTES:
                    raise ValueError("The feed response exceeds the size limit.")
                return bytes(data)
        except OSError as error:
            last_error = error
        finally:
            connection.close()
    raise OSError("The public feed could not be reached.") from last_error


def rss_preview(data):
    if re.search(rb"<!DOCTYPE|<!ENTITY", data.replace(b"\x00", b""), re.I):
        raise ValueError("The feed contains an unsupported document declaration.")
    root = ElementTree.fromstring(data)
    items = []
    for node in [*root.findall("./channel/item"), *root.findall("./{*}entry")][:8]:
        title = node.findtext("{*}title", "").strip()
        source = node.find("{*}link")
        if title:
            items.append({"title": title[:180], "source": (source.get("href") or source.text or "")[:250] if source is not None else ""})
    return items


def observe_public_feed(kind, url):
    try:
        data = fetch_public_document(url, "application/json" if kind == "json" else "application/rss+xml, application/atom+xml, text/xml")
        entries = json.dumps(json.loads(data), ensure_ascii=False)[:4500] if kind == "json" else rss_preview(data)
        return {"status": "available", "kind": kind, "source": url, "entries": entries,
                "observed_at": datetime.now(timezone.utc).isoformat()}
    except (OSError, ValueError, ElementTree.ParseError, http.client.HTTPException, RecursionError):
        return {"status": "unavailable", "kind": kind, "source": url}
