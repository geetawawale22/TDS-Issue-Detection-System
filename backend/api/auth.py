import os
import logging
from hashlib import sha256
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from core.dependencies import require_admin, get_current_user
from db.database import get_db
from db.models import User, PasswordSetupToken
from schemas.auth import ForgotPasswordRequest, LoginRequest,MessageResponse,ResetPasswordRequest,TokenResponse
from schemas.user import UserCreate, UserOut
from core.security import create_access_token,create_invite_token,create_password_reset_token,decode_password_reset_token,hash_password,password_fingerprint,verify_password,decode_invite_token
from services.email_service import send_invite_email, send_password_reset_email
from pydantic import BaseModel
from datetime import datetime, timedelta, timezone


router = APIRouter(prefix="/auth", tags=["Authentication"])
logger = logging.getLogger(__name__)


@router.post("/login", response_model=TokenResponse)
def login(login_data: LoginRequest, db: Session = Depends(get_db)):
    """
    Validates email/password and returns a JWT token on success.
    The email is matched without regard to case.
    """
    user = db.query(User).filter(func.lower(User.email) == str(login_data.email).lower()).first()

    if not user or user.hashed_password is None or not verify_password(login_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated",
        )

    token = create_access_token({
        "user_id": user.id,
        "email": user.email,
        "role": user.role,
    })

    return TokenResponse(
        access_token=token,
        role=user.role,
        full_name=user.full_name,
    )



class UpdateProfileRequest(BaseModel):
    full_name: str


@router.get("/me", response_model=UserOut)
def read_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Returns the logged-in user's own profile — any role, unlike /admin/users/*."""
    db.refresh(current_user)
    return current_user


@router.patch("/me", response_model=UserOut)
def update_me(
    payload: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Self-service profile edit. Only full_name is editable here — role,
    company codes, and active status are admin-managed (see api/admin.py)."""
    full_name = payload.full_name.strip()
    if not full_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Full name is required")

    current_user.full_name = full_name
    db.commit()
    db.refresh(current_user)
    return current_user


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


def _password_problem(password: str) -> str | None:
    """Same rule as the set / reset password screens (utils.isValidPassword)."""
    if len(password) < 8 or len(password) > 128:
        return "New password must be 8 to 128 characters long"
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        return "New password must include a letter and a number"
    return None


@router.post("/change-password", response_model=MessageResponse)
def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Signed-in user changes their own password (My Profile → Change password).

    The new hash also invalidates any password-reset link sent earlier, since
    reset tokens carry a fingerprint of the old hash.
    """
    if current_user.hashed_password is None or not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    problem = _password_problem(payload.new_password)
    if problem:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=problem)
    if verify_password(payload.new_password, current_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New password must be different from the current one")

    current_user.hashed_password = hash_password(payload.new_password)
    db.commit()
    logger.info("Password changed by user_id=%s", current_user.id)
    return MessageResponse(message="Password changed successfully.")


class SetPasswordRequest(BaseModel):
    token: str
    new_password: str


@router.post("/set-password", response_model=MessageResponse)
def set_password(payload: SetPasswordRequest, db: Session = Depends(get_db)):
    """
    Completes first-time password setup for a newly invited user.
    """
    token_data = decode_invite_token(payload.token)
    if token_data is None:
        raise HTTPException(status_code=400, detail="Invalid or expired invite link")

    user = db.query(User).filter(User.id == int(token_data["sub"])).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.hashed_password is not None:
        raise HTTPException(status_code=400, detail="This invite link has already been used")

    problem = _password_problem(payload.new_password)
    if problem:
        raise HTTPException(status_code=400, detail=problem)

    user.hashed_password = hash_password(payload.new_password)
    user.is_active = True
    db.commit()

    return MessageResponse(message="Password set successfully. You can now log in.")


@router.post("/forgot-password", response_model=MessageResponse)
def forgot_password(request: ForgotPasswordRequest, db: Session = Depends(get_db)):
    """Email a reset link when an active account exists.

    The same response is returned for every address to avoid disclosing which
    email addresses belong to users.
    """
    user = db.query(User).filter(
        func.lower(User.email) == str(request.email).lower()
    ).first()
    # Active but no password yet (an admin clicked Activate before the invite
    # was used): there is no password to reset, so the invite branch below
    # sends a fresh set-password link instead.
    if user and user.is_active and user.hashed_password is not None:
        logger.info("Password reset requested for active user_id=%s", user.id)
        token = create_password_reset_token(user.id, user.hashed_password)
        try:
            send_password_reset_email(user.email, token)
            logger.info("Password reset email accepted by SMTP for user_id=%s", user.id)
        except Exception:
            # Do not expose delivery/configuration details to an unauthenticated caller.
            logger.exception("Unable to send password-reset email for user_id=%s", user.id)
    elif user and user.hashed_password is None:
        # Invite was never completed (or the original invite email never
        # arrived) — resend a fresh invite link instead of silently doing
        # nothing, so the user has a way to self-serve into their account.
        logger.info("Resending invite for never-activated user_id=%s", user.id)
        invite_token = create_invite_token(user.id)
        try:
            expiry_hours = int(os.getenv("INVITE_EXPIRE_HOURS", 48))
            audit_row = PasswordSetupToken(
                user_id=user.id,
                token_hash=sha256(invite_token.encode("utf-8")).hexdigest(),
                token_type="invite",
                expires_at=datetime.now(timezone.utc) + timedelta(hours=expiry_hours),
            )
            db.add(audit_row)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Failed to write invite audit log for user_id=%s", user.id)
        try:
            send_invite_email(user.email, user.full_name, invite_token)
            logger.info("Invite email resent by SMTP for user_id=%s", user.id)
        except Exception:
            logger.exception("Unable to resend invite email for user_id=%s", user.id)
    else:
        logger.info("Password reset requested for an unknown or deactivated account")

    return MessageResponse(message="If an account exists for this email, a password reset link has been sent.")


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(request: ResetPasswordRequest, db: Session = Depends(get_db)):
    """Validate a reset token and replace the account password."""
    payload = decode_password_reset_token(request.token)
    if payload is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired password reset link")

    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired password reset link")

    user = db.query(User).filter(User.id == user_id).first()
    if (
        user is None
        or not user.is_active
        or payload.get("password_fingerprint") != password_fingerprint(user.hashed_password)
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired password reset link")

    problem = _password_problem(request.password)
    if problem:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=problem)

    user.hashed_password = hash_password(request.password)
    db.commit()

    return MessageResponse(message="Password reset successfully. Please sign in with your new password.")
