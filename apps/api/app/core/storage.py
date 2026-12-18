"""Supabase Storage, used only from the API service. Buckets are private:
the browser uploads and downloads with short-lived signed links that the
API issues after its own permission check. Without Supabase settings
(tests, local work) an in-memory stand-in is used."""

from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import quote

import httpx
import structlog

from app.core.config import get_settings
from app.core.errors import ApiError

SIGNED_SECONDS = 600
log = structlog.get_logger()


class Storage(Protocol):
    async def upload_url(self, bucket: str, path: str) -> str: ...
    async def download_url(self, bucket: str, path: str, filename: str) -> str: ...
    async def size(self, bucket: str, path: str) -> int | None: ...
    async def delete(self, bucket: str, paths: list[str]) -> None: ...
    async def read_text(self, bucket: str, path: str, max_bytes: int) -> str | None: ...


def _q(path: str) -> str:
    return quote(path, safe="/")


class SupabaseStorage:
    def __init__(self, url: str, secret_key: str) -> None:
        self._base = url.rstrip("/") + "/storage/v1"
        self._headers = {"apikey": secret_key, "content-type": "application/json"}
        self._http = httpx.AsyncClient(timeout=30)

    async def _post(self, path: str, json: dict[str, object]) -> httpx.Response:
        r = await self._http.post(self._base + path, headers=self._headers, json=json)
        if not r.is_success:
            raise ApiError(
                502, "storage_error", f"File storage refused the request: {r.text[:200]}"
            )
        return r

    async def upload_url(self, bucket: str, path: str) -> str:
        r = await self._post(f"/object/upload/sign/{bucket}/{_q(path)}", {})
        return self._base + str(r.json()["url"])

    async def download_url(self, bucket: str, path: str, filename: str) -> str:
        r = await self._post(f"/object/sign/{bucket}/{_q(path)}", {"expiresIn": SIGNED_SECONDS})
        signed = str(r.json().get("signedURL") or r.json().get("signedUrl"))
        return f"{self._base}{signed}&download={quote(filename)}"

    async def size(self, bucket: str, path: str) -> int | None:
        """The stored size, or None when the object isn't there. Reads the
        object's info first (as the official client does), then the listing."""
        r = await self._http.get(
            f"{self._base}/object/info/{bucket}/{_q(path)}", headers=self._headers
        )
        if r.is_success:
            body = r.json()
            meta = body.get("metadata") or {}
            got = body.get("size") or meta.get("size") or meta.get("contentLength")
            if got is not None:
                return int(got)
        else:
            log.info("storage.info_failed", status=r.status_code, body=r.text[:200])
        folder, _, name = path.rpartition("/")
        r = await self._post(
            f"/object/list/{bucket}", {"prefix": folder, "search": name, "limit": 10}
        )
        for item in r.json():
            if item.get("name") == name:
                meta = item.get("metadata") or {}
                return int(meta.get("size") or meta.get("contentLength") or 0)
        return None

    async def read_text(self, bucket: str, path: str, max_bytes: int) -> str | None:
        r = await self._http.get(
            f"{self._base}/object/authenticated/{bucket}/{_q(path)}",
            headers={**self._headers, "range": f"bytes=0-{max_bytes - 1}"},
        )
        if not r.is_success:
            return None
        return r.content[:max_bytes].decode("utf-8", errors="replace")

    async def delete(self, bucket: str, paths: list[str]) -> None:
        for i in range(0, len(paths), 100):
            r = await self._http.request(
                "DELETE",
                f"{self._base}/object/{bucket}",
                headers=self._headers,
                json={"prefixes": paths[i : i + 100]},
            )
            if not r.is_success:
                raise ApiError(502, "storage_error", f"Could not delete files: {r.text[:200]}")


@dataclass
class MemoryStorage:
    """Stand-in for tests and local work: 'uploads' are registered by size."""

    objects: dict[str, int] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)

    async def upload_url(self, bucket: str, path: str) -> str:
        return f"memory://{bucket}/{path}?upload"

    async def download_url(self, bucket: str, path: str, filename: str) -> str:
        return f"memory://{bucket}/{path}?download={quote(filename)}"

    async def size(self, bucket: str, path: str) -> int | None:
        return self.objects.get(f"{bucket}/{path}")

    async def read_text(self, bucket: str, path: str, max_bytes: int) -> str | None:
        t = self.texts.get(f"{bucket}/{path}")
        return t[:max_bytes] if t is not None else None

    async def delete(self, bucket: str, paths: list[str]) -> None:
        for p in paths:
            self.objects.pop(f"{bucket}/{p}", None)


_memory = MemoryStorage()
_live: SupabaseStorage | None = None


def get_storage() -> Storage:
    global _live
    s = get_settings()
    if s.supabase_url and s.supabase_secret_key:
        if _live is None:
            _live = SupabaseStorage(s.supabase_url, s.supabase_secret_key)
        return _live
    return _memory
