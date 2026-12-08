"""My Profile → Change password (POST /auth/change-password)."""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.auth import ChangePasswordRequest, change_password
from core.security import hash_password, verify_password
from db.database import Base
from db.models import User


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture()
def user(db):
    row = User(
        full_name="Asha", username="asha", email="asha@example.test", role="accountant",
        is_active=True, hashed_password=hash_password("OldPass123"),
    )
    db.add(row)
    db.commit()
    return row


def _change(db, user, current, new):
    return change_password(ChangePasswordRequest(current_password=current, new_password=new), user, db)


def test_changes_password(db, user):
    assert _change(db, user, "OldPass123", "NewPass456").message == "Password changed successfully."
    db.refresh(user)
    assert verify_password("NewPass456", user.hashed_password)
    assert not verify_password("OldPass123", user.hashed_password)


@pytest.mark.parametrize("current, new, detail", [
    ("WrongPass1", "NewPass456", "Current password is incorrect"),
    ("OldPass123", "short1", "New password must be 8 to 128 characters long"),
    ("OldPass123", "onlyletters", "New password must include a letter and a number"),
    ("OldPass123", "12345678", "New password must include a letter and a number"),
    ("OldPass123", "OldPass123", "New password must be different from the current one"),
])
def test_rejects(db, user, current, new, detail):
    with pytest.raises(HTTPException) as error:
        _change(db, user, current, new)
    assert error.value.status_code == 400
    assert error.value.detail == detail
    db.refresh(user)
    assert verify_password("OldPass123", user.hashed_password)
