from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import env
from app.models import Setting, User
from app.services import passwords

DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "admin"

UI_KEYS = (
    "admin_username",
    "admin_password",
    "instance_name",
    "device_hostname",
    "github_repo",
    "https_enabled",
    "remote_access",
    "upload_max_mb",
)

# Upload body limit (U44). Hard ceiling so a bad setting cannot blow the Pi.
UPLOAD_MAX_MB_DEFAULT = 100
UPLOAD_MAX_MB_MIN = 10
UPLOAD_MAX_MB_CEILING = 512


def _env_value(key: str) -> str:
    mapping = {
        "admin_username": env.admin_username,
        "admin_password": env.admin_password,
        "instance_name": env.instance_name,
        "device_hostname": env.device_hostname,
        "github_repo": env.github_repo,
    }
    return mapping.get(key, "") or ""


def _default_value(key: str) -> str:
    if key == "admin_username":
        return DEFAULT_ADMIN_USERNAME
    if key == "admin_password":
        return DEFAULT_ADMIN_PASSWORD
    return ""


def get_setting_row(db: Session, key: str) -> Setting | None:
    return db.get(Setting, key)


def get_value(db: Session, key: str) -> str:
    row = get_setting_row(db, key)
    if row is not None and row.value != "":
        return row.value
    env_val = _env_value(key)
    if env_val:
        return env_val
    return _default_value(key)


def get_source(db: Session, key: str) -> str:
    row = get_setting_row(db, key)
    if row is not None and row.value != "":
        return "ui"
    if _env_value(key):
        return "env"
    if _default_value(key):
        return "default"
    return "unset"


def set_value(db: Session, key: str, value: str) -> None:
    row = get_setting_row(db, key)
    now = datetime.now(timezone.utc)
    if row is None:
        db.add(Setting(key=key, value=value, updated_at=now))
    else:
        row.value = value
        row.updated_at = now
    db.commit()


def clear_value(db: Session, key: str) -> None:
    row = get_setting_row(db, key)
    if row is None:
        return
    db.delete(row)
    db.commit()


def get_admin_credentials(db: Session) -> tuple[str, str]:
    return get_value(db, "admin_username"), get_value(db, "admin_password")


def https_enabled(db: Session | None) -> bool:
    # Under StonePi, TLS belongs at nginx/tunnel — never per-app HTTPS.
    if env.stonepi_session_secret.strip():
        return False
    if db is None:
        return False
    return get_value(db, "https_enabled") == "1"


def remote_access_allowed(db: Session | None) -> bool:
    """When False, FileServe refuses clients outside the private LAN (U46). Default on."""
    if db is None:
        return True
    value = get_value(db, "remote_access")
    if value == "":
        return True
    return value == "1"


def set_remote_access(db: Session, allowed: bool) -> None:
    set_value(db, "remote_access", "1" if allowed else "0")


def normalize_upload_max_mb(raw) -> int:
    """Clamp to 10–512 MB; bad input → default 100."""
    try:
        value = int(str(raw or "").strip())
    except (TypeError, ValueError):
        return UPLOAD_MAX_MB_DEFAULT
    return max(UPLOAD_MAX_MB_MIN, min(UPLOAD_MAX_MB_CEILING, value))


def upload_max_mb(db: Session | None) -> int:
    if db is None:
        return UPLOAD_MAX_MB_DEFAULT
    value = get_value(db, "upload_max_mb")
    if value == "":
        return UPLOAD_MAX_MB_DEFAULT
    return normalize_upload_max_mb(value)


def upload_max_bytes(db: Session | None) -> int:
    return upload_max_mb(db) * 1024 * 1024


def set_upload_max_mb(db: Session, mb: int) -> int:
    cleaned = normalize_upload_max_mb(mb)
    set_value(db, "upload_max_mb", str(cleaned))
    return cleaned


def set_https_enabled(db: Session, enabled: bool) -> None:
    if enabled:
        set_value(db, "https_enabled", "1")
    else:
        clear_value(db, "https_enabled")


def using_factory_admin(db: Session) -> bool:
    """True only for solo FileServe when local admin still accepts admin/admin.

    Under StonePi SSO the Auth/Dashboard service owns the factory-password warning —
    FileServe must not keep nagging from a stale local hash.
    """
    if env.stonepi_session_secret.strip():
        return False
    admin = db.query(User).filter(User.role == "admin").order_by(User.id.asc()).first()
    if admin is not None:
        if admin.username != DEFAULT_ADMIN_USERNAME:
            return False
        return passwords.verify_password(admin.password_hash, DEFAULT_ADMIN_PASSWORD)
    username, password = get_admin_credentials(db)
    if username != DEFAULT_ADMIN_USERNAME:
        return False
    return passwords.verify_password(password, DEFAULT_ADMIN_PASSWORD)
