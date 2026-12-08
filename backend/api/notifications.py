"""In-app notifications for the navbar bell (services/notifications.py)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from core.dependencies import get_current_user
from db.database import get_db
from db.models import User
from services import notifications

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("")
def list_notifications(
    limit: int = Query(notifications.LIST_LIMIT, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Latest notifications the user can see (their company codes), newest first."""
    return notifications.list_for_user(db, current_user, limit)


@router.get("/unread-count")
def unread_count(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    return {"unreadCount": notifications.unread_count(db, current_user)}


@router.post("/{notification_id}/read")
def mark_read(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    notifications.mark_read(db, current_user, [notification_id])
    return {"unreadCount": notifications.unread_count(db, current_user)}


@router.post("/read-all")
def mark_all_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    notifications.mark_all_read(db, current_user)
    return {"unreadCount": 0}
