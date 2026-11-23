"""Apply FileServe upload body limit to nginx (U44)."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

from app.services import settings as settings_svc

logger = logging.getLogger("fileserve.upload_limit")

HELPER = Path("/usr/local/sbin/stonepi-fileserve-upload-helper")
# On a StonePi install the helper must be present; run-dev (Windows) skips nginx.
_PI_MARKER = Path("/opt/stonepi")


def helper_available() -> bool:
    return HELPER.is_file() and os.access(HELPER, os.X_OK)


def apply_upload_max_mb(mb: int) -> tuple[bool, str]:
    """Write nginx /files/ body size via the root helper. No-op on Windows run-dev."""
    cleaned = settings_svc.normalize_upload_max_mb(mb)
    if not helper_available():
        if _PI_MARKER.is_dir():
            return False, "Upload helper is not installed on this Pi. Re-run the overlay or install."
        return True, "saved (nginx helper not on this machine)"
    try:
        result = subprocess.run(
            ["sudo", "-n", str(HELPER), "apply", str(cleaned)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("upload helper failed: %s", exc)
        return False, "Could not update the nginx upload limit."
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "").strip() or f"exit {result.returncode}"
        logger.warning("upload helper exit %s: %s", result.returncode, err)
        return False, err[:200]
    return True, f"Upload limit set to {cleaned} MB"
