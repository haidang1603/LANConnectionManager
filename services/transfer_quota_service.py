"""
services/transfer_quota_service.py - Phase 04 persistent transfer quota accounting,
file size validation, and path traversal protection.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional, Tuple

from app.config import AppConfig
from database.database import DatabaseManager
from database.models import TransferUsageLog
from database.repository import ResourceUsageRepository, TransferUsageRepository
from services.resource_alert_service import ResourceAlertService
from services.resource_policy_service import ResourcePolicyService


_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._\- ()]")


def utc_period_keys(now: Optional[datetime] = None) -> Dict[str, str]:
    """Return canonical UTC period keys for DAILY, WEEKLY (ISO week), and MONTHLY."""
    dt = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    iso_year, iso_week, _ = dt.isocalendar()
    return {
        "DAILY": dt.strftime("%Y-%m-%d"),
        "WEEKLY": f"{iso_year}-W{iso_week:02d}",
        "MONTHLY": dt.strftime("%Y-%m"),
    }


def validate_safe_destination_path(
    base_dir: str,
    requested_filename: str,
    allow_overwrite: bool = False,
) -> Tuple[bool, str, Optional[Path]]:
    """Sanitize and validate destination file path to prevent path traversal."""
    if not requested_filename or not requested_filename.strip():
        return False, "Filename cannot be empty.", None

    raw = requested_filename.replace("\\", "/")
    if ".." in raw.split("/") or raw.startswith("/"):
        return False, "Path traversal attempt rejected.", None

    base_name = os.path.basename(raw).strip()
    if not base_name or base_name in (".", ".."):
        return False, "Invalid filename.", None

    safe_name = _SAFE_NAME_RE.sub("_", base_name)
    root = Path(base_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    candidate = (root / safe_name).resolve()

    try:
        candidate.relative_to(root)
    except ValueError:
        return False, "Destination escapes allowed transfer directory.", None

    if not allow_overwrite and candidate.exists():
        stem = candidate.stem
        suffix = candidate.suffix
        counter = 1
        while candidate.exists():
            candidate = (root / f"{stem}_{counter}{suffix}").resolve()
            counter += 1

    return True, "OK", candidate


class TransferQuotaService:
    """Enforces file size limits, persistent daily/weekly/monthly quotas, and byte accounting."""

    def __init__(
        self,
        db: DatabaseManager,
        config: Optional[AppConfig] = None,
        policy_service: Optional[ResourcePolicyService] = None,
        alert_service: Optional[ResourceAlertService] = None,
    ):
        self.db = db
        self.config = config or AppConfig()
        self._usage_repo = ResourceUsageRepository(db)
        self._log_repo = TransferUsageRepository(db)
        self._policy_service = policy_service or ResourcePolicyService(db, config=self.config)
        self._alert_service = alert_service or ResourceAlertService(db, self.config)

    def validate_transfer_request(
        self,
        user_id: Optional[int],
        direction: str,
        declared_size: int,
    ) -> Tuple[bool, str]:
        """Validate file size limit and remaining daily/weekly/monthly quotas before transfer starts."""
        if declared_size < 0:
            return False, "Declared file size cannot be negative."

        limits = self._policy_service.get_effective_limits(user_id)
        dir_u = direction.upper()

        max_size = int(
            limits.get("max_upload_size", self.config.default_max_upload_size)
            if dir_u == "UPLOAD"
            else limits.get("max_download_size", self.config.default_max_download_size)
        )
        if max_size > 0 and declared_size > max_size:
            return False, f"File size ({declared_size} B) exceeds maximum allowed ({max_size} B)."

        if user_id is None:
            return True, "OK"

        keys = utc_period_keys()
        quota_checks = [
            ("DAILY", int(limits.get("daily_quota_bytes", 0))),
            ("WEEKLY", int(limits.get("weekly_quota_bytes", 0))),
            ("MONTHLY", int(limits.get("monthly_quota_bytes", 0))),
        ]
        for period_type, quota_bytes in quota_checks:
            if quota_bytes <= 0:
                continue
            usage = self._usage_repo.get_usage(user_id, period_type, keys[period_type])
            used = usage.uploaded_bytes if dir_u == "UPLOAD" else usage.downloaded_bytes
            if used + declared_size > quota_bytes:
                return (
                    False,
                    f"{period_type.title()} {dir_u.lower()} quota exceeded "
                    f"(used={used} B, requested={declared_size} B, limit={quota_bytes} B).",
                )

        return True, "OK"

    def start_transfer_log(
        self,
        user_id: Optional[int],
        filename: str,
        direction: str,
        declared_bytes: int,
        transfer_id: Optional[int] = None,
    ) -> int:
        return self._log_repo.add(
            TransferUsageLog(
                user_id=user_id,
                transfer_id=transfer_id,
                filename=filename,
                direction=direction.upper(),
                declared_bytes=declared_bytes,
                transferred_bytes=0,
                status="IN_PROGRESS",
            )
        )

    def record_transferred_bytes(
        self,
        user_id: Optional[int],
        direction: str,
        delta_bytes: int,
    ) -> None:
        """Persist actual transferred bytes across daily, weekly, and monthly UTC buckets."""
        if user_id is None or delta_bytes <= 0:
            return
        dir_u = direction.upper()
        up_delta = delta_bytes if dir_u == "UPLOAD" else 0
        down_delta = delta_bytes if dir_u == "DOWNLOAD" else 0
        keys = utc_period_keys()
        for period_type, period_start in keys.items():
            self._usage_repo.add_bytes(user_id, period_type, period_start, up_delta, down_delta)

        limits = self._policy_service.get_effective_limits(user_id)
        for period_type, quota_key in (
            ("DAILY", "daily_quota_bytes"),
            ("WEEKLY", "weekly_quota_bytes"),
            ("MONTHLY", "monthly_quota_bytes"),
        ):
            quota = int(limits.get(quota_key, 0))
            if quota > 0:
                usage = self._usage_repo.get_usage(user_id, period_type, keys[period_type])
                used = usage.uploaded_bytes if dir_u == "UPLOAD" else usage.downloaded_bytes
                self._alert_service.check_quota_threshold(user_id, used, quota, period_type)

    def finish_transfer_log(
        self,
        log_id: Optional[int],
        transferred_bytes: int,
        status: str,
        peak_speed_bps: float = 0.0,
        avg_speed_bps: float = 0.0,
        rejection_reason: str = "",
    ) -> None:
        if log_id is None:
            return
        self._log_repo.update_completion(
            log_id=log_id,
            transferred_bytes=transferred_bytes,
            status=status,
            peak_speed_bps=peak_speed_bps,
            avg_speed_bps=avg_speed_bps,
            rejection_reason=rejection_reason,
        )

    def get_user_quota_summary(self, user_id: int) -> Dict[str, dict]:
        keys = utc_period_keys()
        limits = self._policy_service.get_effective_limits(user_id)
        summary: Dict[str, dict] = {}
        for period_type, quota_key in (
            ("DAILY", "daily_quota_bytes"),
            ("WEEKLY", "weekly_quota_bytes"),
            ("MONTHLY", "monthly_quota_bytes"),
        ):
            usage = self._usage_repo.get_usage(user_id, period_type, keys[period_type])
            summary[period_type] = {
                "period_start": keys[period_type],
                "uploaded_bytes": usage.uploaded_bytes,
                "downloaded_bytes": usage.downloaded_bytes,
                "quota_bytes": int(limits.get(quota_key, 0)),
            }
        return summary
