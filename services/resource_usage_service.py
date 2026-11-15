"""
services/resource_usage_service.py - Phase 04 resource usage aggregation,
historical transfer reports, and per-user resource summaries.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database.database import DatabaseManager
from database.models import TransferUsageLog
from database.repository import (
    ConnectionSessionRepository,
    MemberRepository,
    TransferUsageRepository,
)
from services.connection_limit_service import ConnectionLimitService
from services.permission_service import PermissionService
from services.resource_alert_service import ResourceAlertService
from services.resource_policy_service import ResourcePolicyService
from services.transfer_quota_service import TransferQuotaService


class ResourceUsageService:
    """Aggregates connection, file transfer, quota, and policy violation statistics."""

    def __init__(
        self,
        db: DatabaseManager,
        conn_limit_service: Optional[ConnectionLimitService] = None,
        quota_service: Optional[TransferQuotaService] = None,
        policy_service: Optional[ResourcePolicyService] = None,
        permission_service: Optional[PermissionService] = None,
        alert_service: Optional[ResourceAlertService] = None,
    ):
        self.db = db
        self._conn_repo = ConnectionSessionRepository(db)
        self._transfer_repo = TransferUsageRepository(db)
        self._member_repo = MemberRepository(db)
        self._conn_limit = conn_limit_service or ConnectionLimitService(db)
        self._policy_service = policy_service or ResourcePolicyService(db)
        self._quota_service = quota_service or TransferQuotaService(db, policy_service=self._policy_service)
        self._perm_service = permission_service or PermissionService(db)
        self._alert_service = alert_service or ResourceAlertService(db)

    def get_dashboard_summary(self) -> Dict[str, Any]:
        """Return real-time overview metrics for the Administration Dashboard."""
        active_sessions = self._conn_limit.get_active_sessions()
        tcp_count = sum(1 for s in active_sessions if s.protocol == "TCP")
        udp_count = sum(1 for s in active_sessions if s.protocol == "UDP")
        ft_count = sum(1 for s in active_sessions if s.connection_type == "FILE_TRANSFER")

        logs = self._transfer_repo.get_range(limit=500)
        total_up = sum(l.transferred_bytes for l in logs if l.direction == "UPLOAD")
        total_down = sum(l.transferred_bytes for l in logs if l.direction == "DOWNLOAD")
        completed = sum(1 for l in logs if l.status == "COMPLETED")
        failed = sum(1 for l in logs if l.status in ("FAILED", "REJECTED"))
        cancelled = sum(1 for l in logs if l.status == "CANCELLED")
        current_speed = sum(l.avg_speed_bps for l in logs if l.status == "IN_PROGRESS")

        approaching_quota = 0
        for member in self._member_repo.get_all():
            if member.id is None:
                continue
            q = self._quota_service.get_user_quota_summary(member.id)
            daily = q["DAILY"]
            if daily["quota_bytes"] > 0:
                used = daily["uploaded_bytes"] + daily["downloaded_bytes"]
                if (used / daily["quota_bytes"]) >= 0.8:
                    approaching_quota += 1

        policies = [p for p in self._policy_service.get_all_unified_policies() if p.is_enabled]
        alerts = self._alert_service.get_recent_alerts(limit=50)

        return {
            "active_connections": len(active_sessions),
            "tcp_connections": tcp_count,
            "udp_sessions": udp_count,
            "active_transfers": ft_count,
            "rejected_connections": self._conn_limit.count_rejected(),
            "total_uploaded_bytes": total_up,
            "total_downloaded_bytes": total_down,
            "completed_transfers": completed,
            "failed_transfers": failed,
            "cancelled_transfers": cancelled,
            "current_transfer_speed_bps": current_speed,
            "users_approaching_quota": approaching_quota,
            "active_policies_count": len(policies),
            "recent_violations_count": len(alerts),
        }

    def get_historical_report(
        self,
        preset: str = "7d",
        start_utc: Optional[str] = None,
        end_utc: Optional[str] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Compute historical transfer & usage report for Today / 7d / 30d / Custom."""
        now = datetime.now(timezone.utc)
        if preset == "today":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        elif preset == "7d":
            start = (now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        elif preset == "30d":
            start = (now - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            start = start_utc

        logs: List[TransferUsageLog] = self._transfer_repo.get_range(
            start_utc=start, end_utc=end_utc, user_id=user_id, limit=1000
        )
        upload_bytes = sum(l.transferred_bytes for l in logs if l.direction == "UPLOAD")
        download_bytes = sum(l.transferred_bytes for l in logs if l.direction == "DOWNLOAD")
        speeds = [l.avg_speed_bps for l in logs if l.avg_speed_bps > 0]
        peaks = [l.peak_speed_bps for l in logs if l.peak_speed_bps > 0]

        return {
            "preset": preset,
            "start_utc": start or "",
            "end_utc": end_utc or "",
            "total_transfers": len(logs),
            "upload_volume_bytes": upload_bytes,
            "download_volume_bytes": download_bytes,
            "avg_speed_bps": (sum(speeds) / len(speeds)) if speeds else 0.0,
            "peak_speed_bps": max(peaks) if peaks else 0.0,
            "logs": logs,
        }

    def get_user_resource_summaries(self) -> List[Dict[str, Any]]:
        """Build per-user resource usage, active connections, quotas, and permission summaries."""
        rows: List[Dict[str, Any]] = []
        active_sessions = self._conn_limit.get_active_sessions()
        for member in self._member_repo.get_all():
            if member.id is None:
                continue
            q = self._quota_service.get_user_quota_summary(member.id)
            limits = self._policy_service.get_effective_limits(member.id)
            perms = self._perm_service.get_effective_permissions(member.id)
            granted_count = sum(1 for v in perms.values() if v)
            user_conns = sum(1 for s in active_sessions if s.user_id == member.id)
            rows.append({
                "user_id": member.id,
                "username": member.username,
                "role_name": member.role_name,
                "active_connections": user_conns,
                "max_connections": limits.get("max_connections", 0),
                "daily_uploaded_bytes": q["DAILY"]["uploaded_bytes"],
                "daily_downloaded_bytes": q["DAILY"]["downloaded_bytes"],
                "daily_quota_bytes": q["DAILY"]["quota_bytes"],
                "monthly_uploaded_bytes": q["MONTHLY"]["uploaded_bytes"],
                "monthly_downloaded_bytes": q["MONTHLY"]["downloaded_bytes"],
                "monthly_quota_bytes": q["MONTHLY"]["monthly_quota_bytes"] if "monthly_quota_bytes" in q["MONTHLY"] else q["MONTHLY"]["quota_bytes"],
                "permissions_granted": granted_count,
                "permissions_total": len(perms),
            })
        return rows
