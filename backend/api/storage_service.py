"""
=============================================================================
StudyAI — Persistent Object Storage & Local Cache Service
=============================================================================
Eliminates ephemeral local disk dependency on free-tier PaaS hosts (Render):
1. When SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are configured, all uploaded
   study materials (PDF, DOCX, PPTX, TXT, images) are stored permanently in
   Supabase Storage (free 1 GB private bucket) over HTTPS REST API.
2. Maintains a local MEDIA_ROOT cache for fast background extraction & OCR.
3. If the container restarts or sleeps (Render free tier spin-down), any file
   read or download transparently restores bytes from Supabase Storage.
4. Enforces strict filename sanitization and MEDIA_ROOT path boundary checks.
=============================================================================
"""

import logging
import mimetypes
import os
import re
import uuid
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


def _sanitize_name(filename: str) -> str:
    base_name = os.path.basename(filename or "document.bin")
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", base_name)
    return safe_name[:120] or "document.bin"


def _get_supabase_config() -> tuple[str, str, str]:
    supabase_url = (getattr(settings, "SUPABASE_URL", "") or os.environ.get("SUPABASE_URL", "")).strip().rstrip("/")
    service_key = (
        getattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "")
        or os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
        or os.environ.get("SUPABASE_STORAGE_KEY", "")
    ).strip()
    bucket = (
        getattr(settings, "SUPABASE_STORAGE_BUCKET", "")
        or os.environ.get("SUPABASE_STORAGE_BUCKET", "studyai-documents")
    ).strip() or "studyai-documents"
    return supabase_url, service_key, bucket


def is_supabase_storage_enabled() -> bool:
    supabase_url, service_key, _ = _get_supabase_config()
    return bool(supabase_url and service_key)


def _supabase_headers(service_key: str, content_type: Optional[str] = None) -> dict:
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def _ensure_supabase_bucket(supabase_url: str, service_key: str, bucket: str) -> None:
    """Creates the private storage bucket in Supabase if it does not yet exist."""
    try:
        resp = requests.get(
            f"{supabase_url}/storage/v1/bucket/{quote(bucket)}",
            headers=_supabase_headers(service_key),
            timeout=10,
        )
        if resp.status_code == 200:
            return
        if resp.status_code in (400, 404):
            create_resp = requests.post(
                f"{supabase_url}/storage/v1/bucket",
                headers=_supabase_headers(service_key, "application/json"),
                json={"id": bucket, "name": bucket, "public": False},
                timeout=10,
            )
            if create_resp.status_code not in (200, 201, 409):
                logger.warning(
                    "Supabase bucket check returned %s: %s",
                    create_resp.status_code,
                    create_resp.text[:200],
                )
    except Exception as exc:
        logger.warning("Could not verify Supabase bucket '%s': %s", bucket, exc)


def _object_key_from_stored_path(stored_path: str) -> str:
    clean = str(stored_path or "").replace("\\", "/").lstrip("/")
    if clean.startswith("media/"):
        clean = clean[len("media/"):]
    return clean


def resolve_local_file_path(stored_path: str) -> Path:
    """
    Resolves stored_path inside MEDIA_ROOT safely while rejecting directory traversal.
    Supports both 'media/documents/...' (relative to BASE_DIR) and 'documents/...' (relative to MEDIA_ROOT).
    """
    if not stored_path:
        raise ValueError("Empty storage path.")

    media_root = Path(settings.MEDIA_ROOT).resolve()
    base_dir = Path(settings.BASE_DIR).resolve()
    norm = str(stored_path).replace("\\", "/")

    # Candidate 1: relative to BASE_DIR (standard 'media/documents/<file>')
    cand_base = (base_dir / norm).resolve()
    if cand_base == media_root or media_root in cand_base.parents:
        return cand_base

    # Candidate 2: relative to MEDIA_ROOT ('documents/<file>')
    cand_media = (media_root / norm).resolve()
    if cand_media == media_root or media_root in cand_media.parents:
        return cand_media

    raise ValueError("Access denied: file location is outside permissible storage boundary.")


def store_document_file(file_bytes: bytes, filename: str) -> str:
    """
    Persists uploaded bytes safely.
    - Always writes a local cache under MEDIA_ROOT/documents/ for immediate pipeline use.
    - When Supabase Storage is configured, uploads permanently to Supabase private bucket.
    Returns canonical relative path 'media/documents/<stored_filename>'.
    """
    media_dir = (Path(settings.MEDIA_ROOT).resolve() / "documents").resolve()
    media_dir.mkdir(parents=True, exist_ok=True)

    safe_name = _sanitize_name(filename)
    use_supabase = is_supabase_storage_enabled()

    if use_supabase:
        # Prefix with short UUID in cloud mode so keys never collide across ephemeral restarts
        stem = Path(safe_name).stem
        suffix = Path(safe_name).suffix
        unique_name = f"{uuid.uuid4().hex[:10]}_{stem}{suffix}"
        target_path = (media_dir / unique_name).resolve()
    else:
        target_path = (media_dir / safe_name).resolve()
        counter = 1
        base_stem = target_path.stem
        base_ext = target_path.suffix
        while target_path.exists():
            target_path = (media_dir / f"{base_stem}_{counter}{base_ext}").resolve()
            counter += 1

    if not (target_path == media_dir or media_dir in target_path.parents):
        raise ValueError("Path traversal attempt detected in filename.")

    with open(target_path, "wb") as f:
        f.write(file_bytes)

    rel_path = str(target_path.relative_to(Path(settings.BASE_DIR).resolve())).replace("\\", "/")

    if use_supabase:
        supabase_url, service_key, bucket = _get_supabase_config()
        _ensure_supabase_bucket(supabase_url, service_key, bucket)
        object_key = _object_key_from_stored_path(rel_path)
        mime_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
        upload_url = f"{supabase_url}/storage/v1/object/{quote(bucket)}/{quote(object_key, safe='/')}"

        headers = {
            **_supabase_headers(service_key, mime_type),
            "x-upsert": "true",
        }
        resp = requests.post(upload_url, headers=headers, data=file_bytes, timeout=45)
        if resp.status_code not in (200, 201):
            logger.error(
                "Supabase Storage upload failed (%s): %s",
                resp.status_code,
                resp.text[:300],
            )
            raise RuntimeError(f"Persistent cloud upload failed (HTTP {resp.status_code}).")

    return rel_path


def read_document_bytes(stored_path: str, cache_locally: bool = True) -> bytes:
    """
    Reads file bytes safely. Checks local MEDIA_ROOT cache first; if missing (e.g. after
    Render free-tier restart) and Supabase Storage is configured, downloads from cloud storage.
    """
    local_path = resolve_local_file_path(stored_path)
    if local_path.is_file():
        return local_path.read_bytes()

    if is_supabase_storage_enabled():
        supabase_url, service_key, bucket = _get_supabase_config()
        object_key = _object_key_from_stored_path(stored_path)
        download_url = f"{supabase_url}/storage/v1/object/authenticated/{quote(bucket)}/{quote(object_key, safe='/')}"
        resp = requests.get(download_url, headers=_supabase_headers(service_key), timeout=45)
        if resp.status_code == 200:
            data = resp.content
            if cache_locally:
                try:
                    local_path.parent.mkdir(parents=True, exist_ok=True)
                    local_path.write_bytes(data)
                except Exception as exc:
                    logger.warning("Could not cache restored file locally: %s", exc)
            return data
        logger.warning(
            "Supabase Storage fetch returned %s for %s",
            resp.status_code,
            object_key,
        )

    raise FileNotFoundError(f"Stored document file is missing from storage: {stored_path}")


def delete_document_file(stored_path: str) -> None:
    """Deletes both local cached file and remote Supabase Storage object."""
    if not stored_path:
        return

    try:
        local_path = resolve_local_file_path(stored_path)
        if local_path.is_file():
            local_path.unlink(missing_ok=True)
    except Exception as exc:
        logger.warning("Could not delete local file '%s': %s", stored_path, exc)

    if is_supabase_storage_enabled():
        try:
            supabase_url, service_key, bucket = _get_supabase_config()
            object_key = _object_key_from_stored_path(stored_path)
            delete_url = f"{supabase_url}/storage/v1/object/{quote(bucket)}"
            requests.delete(
                delete_url,
                headers=_supabase_headers(service_key, "application/json"),
                json={"prefixes": [object_key]},
                timeout=15,
            )
        except Exception as exc:
            logger.warning("Could not delete Supabase object '%s': %s", stored_path, exc)


def get_storage_health() -> dict:
    """Reports persistent storage status safely without leaking credentials."""
    if is_supabase_storage_enabled():
        _, _, bucket = _get_supabase_config()
        return {
            "status": "healthy",
            "mode": "supabase_object_storage",
            "persistent": True,
            "bucket": bucket,
        }

    is_render = os.environ.get("RENDER", "").lower() in ("true", "1") or bool(os.environ.get("RENDER_SERVICE_ID"))
    return {
        "status": "degraded" if is_render else "healthy",
        "mode": "local_filesystem",
        "persistent": not is_render,
        "warning": (
            "Running on ephemeral Render disk without SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY; "
            "configure Supabase Storage for permanent uploaded files."
            if is_render
            else ""
        ),
    }
