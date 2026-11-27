from datetime import datetime, timezone
from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, or_, select, update
import httpx
import smtplib
import structlog
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from app.core.config import settings
from app.core.database import get_db
from app.models.notification import Notification
from app.api.routes.auth import get_current_active_user
from app.services.email_transport import send_smtp_message
from app.schemas.notifications import (
    NotificationItem,
    NotificationListResponse,
    NotificationMarkReadResponse,
    NotificationDeleteResponse
)
from app.models.user import User
from app.services.notification_service import create_notification
from pydantic import BaseModel
from typing import Optional, Dict, Any

logger = structlog.get_logger()

router = APIRouter()


class NotificationCreate(BaseModel):
    """Schema for creating a notification."""
    notification_type: str
    subject: str
    message: str
    company_id: int | None = None
    project_id: int | None = None
    ar_content_id: int | None = None
    metadata: dict[str, Any] | None = None


def _send_email_notification_sync(to_email: str, subject: str, html_body: str) -> None:
    msg = MIMEMultipart()
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM_EMAIL
    msg["To"] = to_email
    msg.attach(MIMEText(html_body, "html"))

    send_smtp_message(
        msg,
        settings.SMTP_HOST,
        settings.SMTP_PORT,
        settings.SMTP_USERNAME or None,
        settings.SMTP_PASSWORD or None,
        smtp_module=smtplib,
    )


async def _send_telegram_notification_async(chat_id: str, message: str, max_retries: int = 3) -> None:
    """Send Telegram message with retry on transient failures."""
    for attempt in range(1, max_retries + 1):
        try:
            proxy_url = getattr(settings, "TELEGRAM_PROXY_URL", "") or None
            async with httpx.AsyncClient(proxy=proxy_url) as client:
                await client.post(
                    f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage",
                    json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
                    timeout=10.0,
                )
            return
        except Exception as exc:
            logger.error(
                "telegram_notification_failed",
                chat_id=chat_id,
                attempt=attempt,
                max_retries=max_retries,
                error=str(exc),
                exc_info=True,
            )
            if attempt == max_retries:
                raise


@router.get("")
async def list_notifications(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    stmt = (
        select(Notification)
        .order_by(Notification.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if not getattr(current_user, 'is_super_admin', False):
        stmt = stmt.where(Notification.user_id == current_user.id)
    res = await db.execute(stmt)
    items = res.scalars().all()
    
    # Get total count for pagination — scalar COUNT instead of loading all rows
    count_stmt = select(func.count()).select_from(Notification)
    if not getattr(current_user, 'is_super_admin', False):
        count_stmt = count_stmt.where(Notification.user_id == current_user.id)
    count_res = await db.execute(count_stmt)
    total = count_res.scalar() or 0
    
    notification_items = []
    for n in items:
        meta = dict(n.notification_metadata or {})
        
        # Extract names from metadata or generate defaults
        company_name = meta.get("company_name")
        project_name = meta.get("project_name") 
        ar_content_name = meta.get("ar_content_name")
        
        # Use subject as title, or generate from type
        title = n.subject or meta.get("title") or n.notification_type.replace("_", " ").title()
        
        notification_items.append(
            NotificationItem(
                id=n.id,
                title=title,
                message=n.message or "",
                type=n.notification_type,
                is_read=bool(meta.get("is_read", False)),
                read_at=meta.get("read_at"),
                created_at=n.created_at,
                metadata=meta,
                company_name=company_name,
                project_name=project_name,
                ar_content_name=ar_content_name,
            )
        )
    
    return NotificationListResponse(
        items=notification_items,
        total=total,
        page=(offset // limit) + 1,
        page_size=limit,
        total_pages=(total + limit - 1) // limit
    )


@router.post("/mark-all-read", response_model=NotificationMarkReadResponse)
async def mark_all_notifications_read(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Mark all notifications as read.

    Loads only id + metadata columns (not full rows) and skips
    already-read notifications to reduce I/O.
    """
    stmt = select(Notification.id, Notification.notification_metadata)
    if not getattr(current_user, 'is_super_admin', False):
        stmt = stmt.where(Notification.user_id == current_user.id)
    res = await db.execute(stmt)
    rows = res.all()

    updated = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    for row_id, meta_raw in rows:
        meta = dict(meta_raw or {})
        if meta.get("is_read"):
            continue
        meta["is_read"] = True
        meta["read_at"] = now_iso
        await db.execute(
            update(Notification)
            .where(Notification.id == row_id)
            .values(notification_metadata=meta)
        )
        updated += 1

    await db.commit()
    return NotificationMarkReadResponse(
        success=True,
        message=f"Marked {updated} notifications as read"
    )


@router.post("/mark-read", response_model=NotificationMarkReadResponse)
async def mark_notifications_read(
    ids: list[int],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if not ids:
        return NotificationMarkReadResponse(success=False, message="No notification IDs provided")

    stmt = select(Notification).where(Notification.id.in_(ids))
    if not getattr(current_user, 'is_super_admin', False):
        _company_id = getattr(current_user, 'company_id', None)
        if _company_id is None:
            raise HTTPException(status_code=403, detail="Access denied: user has no company assignment")
        stmt = stmt.where(
            Notification.company_id == _company_id,
            or_(
                Notification.user_id == current_user.id,
                Notification.user_id.is_(None),  # company-wide notices
            ),
        )
    res = await db.execute(stmt)
    items = res.scalars().all()

    updated = 0
    for n in items:
        meta = dict(n.notification_metadata or {})
        if not meta.get("is_read"):
            meta["is_read"] = True
            meta["read_at"] = datetime.now(timezone.utc).isoformat()
            n.notification_metadata = meta
            updated += 1

    await db.commit()
    return NotificationMarkReadResponse(
        success=True,
        message=f"Marked {updated} notifications as read"
    )


@router.delete("/{notification_id}", response_model=NotificationDeleteResponse)
async def delete_notification(
    notification_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    n = await db.get(Notification, notification_id)
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")

    if not getattr(current_user, 'is_super_admin', False):
        if n.user_id != current_user.id:
            raise HTTPException(status_code=403, detail="Access denied to this notification")

    await db.delete(n)
    await db.commit()
    return NotificationDeleteResponse(
        success=True,
        message=f"Notification {notification_id} deleted"
    )


@router.post("", response_model=NotificationItem)
async def create_notification_endpoint(
    notification_data: NotificationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Create a new notification."""
    if not getattr(current_user, 'is_super_admin', False):
        if notification_data.company_id != getattr(current_user, 'company_id', None):
            raise HTTPException(status_code=403, detail="Access denied to this company")

    notification = await create_notification(
        db=db,
        notification_type=notification_data.notification_type,
        subject=notification_data.subject,
        message=notification_data.message,
        company_id=notification_data.company_id,
        project_id=notification_data.project_id,
        ar_content_id=notification_data.ar_content_id,
        metadata=notification_data.metadata,
        user_id=current_user.id,
    )
    
    meta = dict(notification.notification_metadata or {})
    return NotificationItem(
        id=notification.id,
        title=notification.subject or notification.notification_type.replace("_", " ").title(),
        message=notification.message or "",
        type=notification.notification_type,
        is_read=bool(meta.get("is_read", False)),
        read_at=meta.get("read_at"),
        created_at=notification.created_at,
        metadata=meta,
        company_name=meta.get("company_name"),
        project_name=meta.get("project_name"),
        ar_content_name=meta.get("ar_content_name"),
    )


@router.post("/test")
async def test_notification(
    email: str,
    chat_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_active_user),
):
    if not getattr(current_user, 'is_super_admin', False):
        raise HTTPException(status_code=403, detail="Only super admins can send test notifications")
    background_tasks.add_task(
        _send_email_notification_sync,
        email,
        "Test Email",
        "<p>V-Portal test email</p>",
    )
    if settings.TELEGRAM_BOT_TOKEN:
        background_tasks.add_task(
            _send_telegram_notification_async,
            chat_id,
            "V-Portal test message",
        )
    return {"status": "queued"}


@router.post("/test-telegram")
async def test_telegram_from_settings(
    telegram_bot_token: str = Form(""),
    telegram_admin_chat_id: str = Form(""),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if not getattr(current_user, 'is_super_admin', False):
        raise HTTPException(status_code=403, detail="Only super admins can test Telegram notifications")
    """Send a test Telegram message using bot token and chat ID from DB settings.
    Always returns 200 with status/detail so the UI can show the result without 502."""
    from app.services.settings_service import SettingsService

    try:
        svc = SettingsService(db)
        all_settings = await svc.get_all_settings()
        bot_token = telegram_bot_token.strip() or (all_settings.notifications.telegram_bot_token or "").strip()
        chat_id = telegram_admin_chat_id.strip() or (all_settings.notifications.telegram_admin_chat_id or "").strip()
    except Exception as e:
        return {"status": "error", "detail": f"Ошибка загрузки настроек: {e}"}

    if not bot_token or not chat_id:
        return {"status": "error", "detail": "Заполните Bot Token и Chat ID в настройках уведомлений"}

    try:
        proxy_url = getattr(settings, "TELEGRAM_PROXY_URL", "") or None
        async with httpx.AsyncClient(timeout=15.0, proxy=proxy_url) as client:
            resp = await client.post(
                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": "✅ <b>V-Portal</b> — тестовое сообщение.\nУведомления работают!",
                    "parse_mode": "HTML",
                },
            )
        if resp.status_code == 200:
            return {"status": "ok", "detail": "Сообщение отправлено"}
        try:
            body = resp.json()
            msg = body.get("description", f"Код {resp.status_code}")
        except Exception:
            msg = f"Telegram API вернул {resp.status_code}"
        return {"status": "error", "detail": msg}
    except httpx.TimeoutException:
        return {"status": "error", "detail": "Таймаут при обращении к Telegram"}
    except httpx.HTTPError as exc:
        return {"status": "error", "detail": f"Ошибка подключения: {exc!s}"}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}
@router.post("/test-email")
async def test_email_from_settings(
    smtp_host: str = Form(""),
    smtp_port: int = Form(587),
    smtp_username: str = Form(""),
    smtp_password: str = Form(""),
    smtp_from_email: str = Form(""),
    recipient_email: str = Form(""),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Send a test email using current form values, falling back to saved settings."""
    from app.services.settings_service import SettingsService

    def _clean_text(value: object) -> str:
        return value.strip() if isinstance(value, str) else ""

    def _clean_port(value: object) -> int:
        return value if isinstance(value, int) else 587

    try:
        svc = SettingsService(db)
        all_settings = await svc.get_all_settings()
        notifications = all_settings.notifications
        host = _clean_text(smtp_host) or _clean_text(notifications.smtp_host)
        port = _clean_port(smtp_port) or _clean_port(notifications.smtp_port)
        username = _clean_text(smtp_username) or _clean_text(notifications.smtp_username)
        password = _clean_text(smtp_password) or _clean_text(notifications.smtp_password)
        from_email = _clean_text(smtp_from_email) or _clean_text(notifications.smtp_from_email)
        recipient_setting = _clean_text(getattr(notifications, "notification_recipient_email", ""))
        recipient = _clean_text(recipient_email) or recipient_setting or _clean_text(current_user.email)
    except Exception as exc:
        return {"status": "error", "detail": f"Не удалось загрузить настройки: {exc}"}

    if not host or not from_email or not recipient:
        return {"status": "error", "detail": "Заполните SMTP-сервер, email отправителя и email пользователя"}

    if not getattr(current_user, 'is_super_admin', False):
        raise HTTPException(status_code=403, detail="Only super admins can test email notifications")

    msg = MIMEMultipart()
    msg["Subject"] = "V-Portal: test email"
    msg["From"] = from_email
    msg["To"] = recipient
    msg.attach(MIMEText("Тестовое письмо V-Portal. Email-настройки работают.", "plain", "utf-8"))

    try:
        send_smtp_message(msg, host, port, username or None, password or None, timeout=15, smtp_module=smtplib)
        return {"status": "ok", "detail": f"Тестовое письмо отправлено на {recipient}"}
    except Exception as exc:
        return {"status": "error", "detail": f"SMTP ошибка: {exc}"}
