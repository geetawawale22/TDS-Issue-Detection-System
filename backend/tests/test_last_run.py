"""Header "Last analysed": the newest run's date and time for the company on screen."""

from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import tracked_issues
from db.database import Base
from db.models import RuleRun, User

ADMIN = User(id=1, role="admin")


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def test_no_run_yet(db):
    assert tracked_issues.last_rule_run(company_code="", current_user=ADMIN, db=db) == {"createdAt": None, "source": None}


def test_newest_run_for_the_company_on_screen(db):
    db.add(RuleRun(id=1, source="upload", company_codes="1001", created_at=datetime(2026, 12, 1, 9, 0)))
    db.add(RuleRun(id=2, source="sap_api", company_codes="1001,1079", created_at=datetime(2026, 12, 9, 14, 35)))
    db.add(RuleRun(id=3, source="upload", company_codes="1081", created_at=datetime(2026, 12, 10, 8, 5)))
    db.commit()

    every = tracked_issues.last_rule_run(company_code="", current_user=ADMIN, db=db)
    assert every == {"createdAt": "2026-12-10T08:05:00", "source": "upload"}

    one = tracked_issues.last_rule_run(company_code="1079", current_user=ADMIN, db=db)
    assert one == {"createdAt": "2026-12-09T14:35:00", "source": "sap_api"}

    none = tracked_issues.last_rule_run(company_code="9999", current_user=ADMIN, db=db)
    assert none["createdAt"] is None
