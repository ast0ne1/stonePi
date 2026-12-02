from __future__ import annotations

import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from stonepi_auth import APP_CATALOG

LEVEL_HEALTHY = "healthy"
LEVEL_ATTENTION = "attention"
LEVEL_CRITICAL = "critical"

DISK_ATTENTION_PCT = 75
DISK_SERIOUS_PCT = 85
DISK_CRITICAL_PCT = 95
BACKUP_ATTENTION_DAYS = 8


def _unit_status(unit: str) -> str:
    return _unit_statuses([unit]).get(unit, "unknown")


def _unit_statuses(units: list[str]) -> dict[str, str]:
    cleaned = [str(unit or "").strip() for unit in units]
    if os.name == "nt" or shutil.which("systemctl") is None:
        return {unit: "local" for unit in cleaned if unit}
    unique: list[str] = []
    seen: set[str] = set()
    for unit in cleaned:
        if unit and unit not in seen:
            seen.add(unit)
            unique.append(unit)
    if not unique:
        return {}
    try:
        result = subprocess.run(
            ["systemctl", "is-active", *unique],
            capture_output=True,
            text=True,
            check=False,
            timeout=8,
        )
        lines = (result.stdout or "").strip().splitlines()
        out: dict[str, str] = {}
        for index, unit in enumerate(unique):
            value = lines[index].strip() if index < len(lines) else ""
            out[unit] = value or "unknown"
        return out
    except Exception:
        return {unit: "unknown" for unit in unique}


def _probe(url: str, timeout: float = 1.0, client: httpx.Client | None = None) -> dict:
    try:
        if client is not None:
            response = client.get(url)
        else:
            with httpx.Client(timeout=timeout, follow_redirects=True) as owned:
                response = owned.get(url)
        return {"ok": response.status_code < 500, "status": response.status_code}
    except Exception as exc:
        return {"ok": False, "status": 0, "error": str(exc)}


def _disk_pct(data_dir: Path | None = None) -> int | None:
    target = Path("/var/lib/stonepi") if Path("/var/lib/stonepi").exists() else Path("/")
    try:
        usage = os.statvfs(target)
        total = usage.f_blocks * usage.f_frsize
        free = usage.f_bavail * usage.f_frsize
        if total <= 0:
            return None
        return max(0, min(100, int(round(100 * (total - free) / total))))
    except Exception:
        if os.name == "nt":
            try:
                total, used, _free = shutil.disk_usage(data_dir or Path.cwd())
                if total <= 0:
                    return None
                return max(0, min(100, int(round(100 * used / total))))
            except Exception:
                return None
        return None


def _backup_age_days(backup: dict) -> float | None:
    stamp = str(backup.get("timestamp") or backup.get("finished_at") or backup.get("time") or "").strip()
    if not stamp:
        return None
    try:
        cleaned = stamp.replace("Z", "+00:00")
        if " " in cleaned and "T" not in cleaned:
            cleaned = cleaned.replace(" ", "T", 1)
        dt = datetime.fromisoformat(cleaned[:26])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds() / 86400
    except Exception:
        return None


def _stamp_age_days(stamp: str) -> float | None:
    return _backup_age_days({"timestamp": stamp})


def network_backup_reasons(backup: dict) -> list[tuple[str, str]]:
    """Attention reasons for the network copy (F26). Never critical: a good local copy exists,
    and a failed local backup is already critical on its own. Nothing while Network is off."""
    net = backup.get("network") if isinstance(backup.get("network"), dict) else {}
    if not net or not net.get("enabled"):
        return []
    status = str(net.get("status") or "").strip().lower()
    if status in {"failed", "error"}:
        return [(LEVEL_ATTENTION, "Network backup failed")]
    if status != "ok":
        return []
    # The newest proof the copy is there: the last send or the last "already there" check.
    ages = [a for a in (_stamp_age_days(str(net.get("checked_at") or "")),
                        _stamp_age_days(str(net.get("timestamp") or ""))) if a is not None]
    if not ages:
        return []
    age = min(ages)
    try:
        limit = int(net.get("max_age_days") or 9)
    except (TypeError, ValueError):
        limit = 9
    if age >= limit:
        return [(LEVEL_ATTENTION, f"Network backup {int(age)}d old")]
    return []


def evaluate(
    *,
    health_url_for: Callable[[dict], str],
    backup_info: Callable[[], dict],
    disabled_ids: set[str] | None = None,
    data_dir: Path | None = None,
    catalog: list[dict[str, Any]] | None = None,
) -> dict:
    """Return Watch rollup for every catalog app plus host checks."""
    disabled = disabled_ids or set()
    apps_meta = list(catalog if catalog is not None else APP_CATALOG)
    app_rows: list[dict] = []
    statuses = _unit_statuses([str(item.get("unit") or "") for item in apps_meta])

    def check_one(item: dict, client: httpx.Client) -> dict:
        app_id = item["id"]
        enabled = app_id not in disabled
        unit = statuses.get(str(item.get("unit") or ""), "unknown")
        health = {"ok": False, "status": 0}
        if enabled:
            health = _probe(health_url_for(item), client=client)
        running = bool(health.get("ok")) and unit in {"active", "local", "activating"}
        level = LEVEL_HEALTHY
        if not enabled:
            level = LEVEL_HEALTHY
        elif app_id == "auth" and not running:
            level = LEVEL_CRITICAL
        elif not running:
            level = LEVEL_ATTENTION
        return {
            "id": app_id,
            "n": item.get("name") or app_id,
            "enabled": enabled,
            "installed": True,
            "running": running if enabled else False,
            "unit": unit,
            "health_ok": bool(health.get("ok")),
            "level": level,
        }

    with httpx.Client(timeout=1.0, follow_redirects=True) as client:
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(apps_meta)))) as pool:
            futures = {pool.submit(check_one, item, client): item for item in apps_meta}
            for future in as_completed(futures):
                app_rows.append(future.result())
    app_rows.sort(key=lambda row: str(row["id"]))

    backup = backup_info() or {}
    backup_status = str(backup.get("status") or "").strip().lower()
    age_days = _backup_age_days(backup)
    disk = _disk_pct(data_dir)

    reasons: list[str] = []
    level = LEVEL_HEALTHY

    def raise_to(next_level: str, reason: str) -> None:
        nonlocal level
        order = {LEVEL_HEALTHY: 0, LEVEL_ATTENTION: 1, LEVEL_CRITICAL: 2}
        if order[next_level] > order[level]:
            level = next_level
        reasons.append(reason)

    for row in app_rows:
        if not row["enabled"]:
            continue
        if row["level"] == LEVEL_CRITICAL:
            raise_to(LEVEL_CRITICAL, f"{row['n']} is down")
        elif row["level"] == LEVEL_ATTENTION:
            raise_to(LEVEL_ATTENTION, f"{row['n']} is not running")

    if backup_status in {"failed", "error"}:
        raise_to(LEVEL_CRITICAL, "Backup failed")
    elif age_days is None and backup_status in {"", "none", "unknown"}:
        raise_to(LEVEL_ATTENTION, "No backup recorded")
    elif age_days is not None and age_days >= BACKUP_ATTENTION_DAYS:
        raise_to(LEVEL_ATTENTION, f"Backup {int(age_days)}d ago")
    for net_level, net_reason in network_backup_reasons(backup):
        raise_to(net_level, net_reason)

    if disk is not None:
        if disk >= DISK_CRITICAL_PCT:
            raise_to(LEVEL_CRITICAL, f"Disk {disk}% full")
        elif disk >= DISK_SERIOUS_PCT:
            raise_to(LEVEL_ATTENTION, f"Disk {disk}% used — serious")
        elif disk >= DISK_ATTENTION_PCT:
            raise_to(LEVEL_ATTENTION, f"Disk {disk}% used")

    return {
        "level": level,
        **summarize(reasons, app_rows),
        "reasons": reasons[:8],
        "apps": app_rows,
        "disk_pct": disk,
        "backup_status": backup_status or "none",
        "backup_age_days": age_days,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


MULTIPLE_NOT_RUNNING = "Multiple services are not running"


def summarize(reasons: list[str], apps: list[dict]) -> dict:
    """Headline for a Watch snapshot: ``summary`` + optional ``summary_detail``.

    The headline is the first reason. When that is an app "is not running" and
    two or more enabled apps are not running, it becomes "Multiple services are
    not running" with the app names in ``summary_detail`` (shown smaller on
    Health; plain-text consumers should use :func:`summary_text`).
    """
    if not reasons:
        return {"summary": "All clear", "summary_detail": ""}
    not_running = [
        str(row.get("n") or row.get("id") or "")
        for row in apps
        if row.get("enabled", True) and row.get("level") == LEVEL_ATTENTION
    ]
    first = reasons[0]
    if len(not_running) > 1 and first.endswith(" is not running"):
        return {"summary": MULTIPLE_NOT_RUNNING, "summary_detail": ", ".join(not_running)}
    return {"summary": first, "summary_detail": ""}


def summary_text(watch: dict) -> str:
    """One-line headline for plain-text surfaces (TRMNL, phone): summary + (detail)."""
    summary = str(watch.get("summary") or "").strip()
    detail = str(watch.get("summary_detail") or "").strip()
    return f"{summary} ({detail})" if summary and detail else summary
