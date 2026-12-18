"""Dual-mode uploaded file storage: GCS bucket online, local volume offline."""

from pathlib import Path

from . import config


def is_online() -> bool:
    return bool(config.GCS_BUCKET)


def _gcs_blob(filename_key: str):
    from google.cloud import storage

    client = storage.Client()
    bucket = client.bucket(config.GCS_BUCKET)
    prefix = f"{config.GCS_PREFIX}/" if config.GCS_PREFIX else ""
    return bucket.blob(f"{prefix}files/{filename_key}")


def stage_for_extraction(filename_key: str, data: bytes) -> Path:
    folder = config.STATE_DIR / "files"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename_key
    path.write_bytes(data)
    if is_online():
        blob = _gcs_blob(filename_key)
        blob.upload_from_string(data)
    return path


def finish_staging(filename_key: str) -> None:
    if is_online():
        (config.STATE_DIR / "files" / filename_key).unlink(missing_ok=True)


def delete_blob(filename_key: str) -> None:
    if is_online():
        from google.api_core.exceptions import NotFound

        try:
            _gcs_blob(filename_key).delete()
        except NotFound:
            pass
    (config.STATE_DIR / "files" / filename_key).unlink(missing_ok=True)
