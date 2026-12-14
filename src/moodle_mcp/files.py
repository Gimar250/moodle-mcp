"""Shared download area with expiring, signed URLs.

The MCP servers run on a remote host, so a tool that saves a file must not
return a path on that host: the caller cannot reach it. Artifacts are stored
here and handed out as short-lived signed URLs served by the moodle-mcp
process (the `/files/{key}` route in `server.py`). The bytes travel over HTTP,
never through the model context and never over SSH.

Other MCP containers share the same folder (e.g. the Google Drive MCP writes
to its `/downloads` volume), so any file placed here can be signed on demand.

Layout under FILES_DIR (default `./files`):

    <key>             raw bytes; <key> is a relative path (<uuid> for stored
                      files, or e.g. `Tema 1.pdf` for files left by others)
    .meta/<sha256>.json  optional metadata {"filename", "content_type", ...}
"""

from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from typing_extensions import TypedDict
from urllib.parse import quote, urlencode

DEFAULT_TTL_SECONDS = 900
DEFAULT_MAX_FILE_BYTES = 256 * 1024 * 1024
DEFAULT_MAX_CACHE_BYTES = 2 * 1024 * 1024 * 1024

_META_DIR = ".meta"
_EPHEMERAL_SECRET = secrets.token_hex(32)
_LOCK = threading.Lock()


@dataclass(frozen=True)
class StoredFile:
    id: str
    filename: str
    size_bytes: int
    content_type: str


@dataclass(frozen=True)
class ResolvedFile:
    path: Path
    filename: str
    size_bytes: int
    content_type: str


class DownloadLink(TypedDict):
    path: str
    filename: str
    size_bytes: int
    content_type: str
    download_url: str
    expires_at: int


class DownloadEntry(TypedDict):
    path: str
    filename: str
    size_bytes: int
    content_type: str
    modified_at: int


def files_dir() -> Path:
    return Path(os.getenv("MOODLE_MCP_FILES_DIR", "files")).resolve()


def public_base() -> str:
    return os.getenv("MOODLE_MCP_PUBLIC_BASE", "http://127.0.0.1:8096").rstrip("/")


def ttl_seconds() -> int:
    return int(os.getenv("MOODLE_MCP_FILE_TTL_SECONDS", DEFAULT_TTL_SECONDS))


def _secret() -> bytes:
    return os.getenv("MOODLE_MCP_FILE_SECRET", _EPHEMERAL_SECRET).encode()


def _max_file_bytes() -> int:
    return int(os.getenv("MOODLE_MCP_MAX_FILE_BYTES", DEFAULT_MAX_FILE_BYTES))


def _max_cache_bytes() -> int:
    return int(os.getenv("MOODLE_MCP_MAX_CACHE_BYTES", DEFAULT_MAX_CACHE_BYTES))


def _safe_path(key: str) -> Path | None:
    """Resolve `key` inside FILES_DIR, refusing absolute paths and `..`."""
    if not key:
        return None
    folder = files_dir()
    relative = Path(key)
    if relative.is_absolute() or ".." in relative.parts:
        return None
    path = (folder / relative).resolve()
    return path if path.is_relative_to(folder) else None


def _meta_path(key: str) -> Path:
    digest = hashlib.sha256(key.encode()).hexdigest()
    return files_dir() / _META_DIR / f"{digest}.json"


def signature(key: str, expires_at: int) -> str:
    message = f"{key}:{expires_at}".encode()
    return hmac.new(_secret(), message, hashlib.sha256).hexdigest()


def store(chunks: Iterable[bytes], filename: str, content_type: str) -> StoredFile:
    """Write a stream of chunks under a fresh id and return its metadata."""
    folder = files_dir()
    folder.mkdir(parents=True, exist_ok=True)
    key = uuid.uuid4().hex
    data_path = folder / key
    tmp_path = folder / f".{key}.part"
    limit = _max_file_bytes()
    size = 0
    try:
        with tmp_path.open("wb") as fh:
            for chunk in chunks:
                if not chunk:
                    continue
                size += len(chunk)
                if size > limit:
                    raise ValueError(f"file exceeds the {limit} byte limit")
                fh.write(chunk)
        os.replace(tmp_path, data_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise

    meta_path = _meta_path(key)
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "key": key,
        "filename": filename,
        "content_type": content_type,
        "created": time.time(),
    }
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    sweep()
    return StoredFile(
        id=key, filename=filename, size_bytes=size, content_type=content_type
    )


def describe(key: str) -> ResolvedFile | None:
    """Return the file behind `key` (metadata is optional), if it exists."""
    path = _safe_path(key)
    if path is None or not path.is_file():
        return None
    filename = path.name
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    try:
        meta = json.loads(_meta_path(key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    filename = str(meta.get("filename") or filename)
    content_type = str(meta.get("content_type") or content_type)
    return ResolvedFile(
        path=path,
        filename=filename,
        size_bytes=path.stat().st_size,
        content_type=content_type,
    )


def signed_url(
    key: str, base: str | None = None, ttl: int | None = None
) -> tuple[str, int]:
    """Return `(url, expires_at)` for a file in the download area."""
    expires_at = int(time.time()) + (ttl if ttl is not None else ttl_seconds())
    query = urlencode({"exp": expires_at, "sig": signature(key, expires_at)})
    return f"{base or public_base()}/files/{quote(key, safe='/')}?{query}", expires_at


def resolve(key: str, expires_at: int, sig: str) -> ResolvedFile | None:
    """Validate a signed URL and return the file it points at, if any."""
    if expires_at < time.time():
        return None
    if not hmac.compare_digest(signature(key, expires_at), sig):
        return None
    return describe(key)


def list_files(limit: int = 200) -> list[DownloadEntry]:
    """List the files in the download area, newest first."""
    folder = files_dir()
    if not folder.is_dir():
        return []
    meta_dir = folder / _META_DIR
    entries: list[DownloadEntry] = []
    for path in folder.rglob("*"):
        if not path.is_file() or meta_dir in path.parents or path.suffix == ".part":
            continue
        key = path.relative_to(folder).as_posix()
        info = describe(key)
        if info is None:
            continue
        entries.append(
            {
                "path": key,
                "filename": info.filename,
                "size_bytes": info.size_bytes,
                "content_type": info.content_type,
                "modified_at": int(path.stat().st_mtime),
            }
        )
    entries.sort(key=lambda entry: entry["modified_at"], reverse=True)
    return entries[:limit]


def delete(key: str) -> bool:
    """Delete a file (and its metadata) from the download area."""
    path = _safe_path(key)
    if path is None or not path.is_file():
        return False
    if (files_dir() / _META_DIR) in path.parents:
        return False
    path.unlink(missing_ok=True)
    _meta_path(key).unlink(missing_ok=True)
    return True


def sweep() -> None:
    """Delete expired files and enforce the total cache size limit."""
    folder = files_dir()
    if not folder.is_dir():
        return
    now = time.time()
    ttl = ttl_seconds()
    max_bytes = _max_cache_bytes()
    meta_dir = folder / _META_DIR
    with _LOCK:
        entries: list[tuple[float, int, Path]] = []
        for path in folder.rglob("*"):
            if not path.is_file() or meta_dir in path.parents or path.suffix == ".part":
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            entries.append((stat.st_mtime, stat.st_size, path))

        total = sum(size for _, size, _ in entries)
        for mtime, size, path in sorted(entries):
            if mtime + ttl > now and total <= max_bytes:
                break
            key = path.relative_to(folder).as_posix()
            path.unlink(missing_ok=True)
            _meta_path(key).unlink(missing_ok=True)
            total -= size

        for meta in meta_dir.glob("*.json") if meta_dir.is_dir() else []:
            try:
                key = json.loads(meta.read_text(encoding="utf-8")).get("key")
            except (OSError, ValueError):
                key = None
            if key is None or not (folder / key).is_file():
                meta.unlink(missing_ok=True)

        for part in folder.rglob("*.part"):
            try:
                if part.stat().st_mtime + ttl < now:
                    part.unlink(missing_ok=True)
            except OSError:
                pass
