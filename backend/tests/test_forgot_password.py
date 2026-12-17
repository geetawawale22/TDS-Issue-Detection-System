"""Forgot password (POST /auth/forgot-password): which email each kind of account gets."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import api.auth as auth_api
from api.auth import forgot_password
from core.security import hash_password
from db.database import Base
from db.models import User
from schemas.auth import ForgotPasswordRequest

GENERIC = "If an account exists for this email, a password reset link has been sent."


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture()
def sent(monkeypatch):
    """Records the emails instead of sending them."""
    mails = []
    monkeypatch.setattr(auth_api, "send_password_reset_email", lambda email, token: mails.append(("reset", email)))
    monkeypatch.setattr(auth_api, "send_invite_email", lambda email, name, token: mails.append(("invite", email)))
    return mails


def _user(db, email, *, active, password):
    row = User(
        full_name="Asha", username=email.split("@")[0], email=email, role="accountant",
        is_active=active, hashed_password=hash_password(password) if password else None,
    )
    db.add(row)
    db.commit()
    return row


def _forgot(db, email):
    return forgot_password(ForgotPasswordRequest(email=email), db).message


def test_active_user_with_password_gets_reset_link(db, sent):
    _user(db, "asha@example.com", active=True, password="OldPass123")
    assert _forgot(db, "asha@example.com") == GENERIC
    assert sent == [("reset", "asha@example.com")]


def test_activated_user_without_password_gets_invite_not_error(db, sent):
    # Admin clicked Activate before the invite link was used: used to raise a 500.
    _user(db, "ravi@example.com", active=True, password=None)
    assert _forgot(db, "ravi@example.com") == GENERIC
    assert sent == [("invite", "ravi@example.com")]


def test_invited_user_without_password_gets_invite(db, sent):
    _user(db, "meera@example.com", active=False, password=None)
    assert _forgot(db, "meera@example.com") == GENERIC
    assert sent == [("invite", "meera@example.com")]


def test_deactivated_user_and_unknown_email_get_nothing(db, sent):
    _user(db, "old@example.com", active=False, password="OldPass123")
    assert _forgot(db, "old@example.com") == GENERIC
    assert _forgot(db, "nobody@example.com") == GENERIC
    assert sent == []
