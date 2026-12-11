"""Test configuration.

Environment is pinned before the application package is imported, so the suite
never picks up a developer's ``.env`` or touches a real database.
"""
from __future__ import annotations

import os
import tempfile
from datetime import datetime as _datetime, timezone as _timezone
from decimal import Decimal
from pathlib import Path

from cryptography.fernet import Fernet

_TMP_DB = Path(tempfile.gettempdir()) / "outcalling_test.sqlite3"

os.environ.update(
    {
        # Read no dotenv file at all. Without this the suite inherits whichever
        # provider credentials the developer happens to have in backend/.env,
        # so tests can pass here and fail on a clean checkout — which they did.
        "ENV_FILE": "",
        "ENVIRONMENT": "local",
        "DATABASE_URL": f"sqlite:///{_TMP_DB}",
        "JWT_SECRET": "t" * 64,
        "CREDENTIAL_ENCRYPTION_KEYS": Fernet.generate_key().decode(),
        "CORS_ALLOWED_ORIGINS": "http://localhost:8080",
        "OUTBOUND_HTTP_ALLOWED_HOSTS": "crm.example.com",
        "RATE_LIMIT_ENABLED": "false",
        "CALL_CREDIT_COST": "0.50",
        # Platform carrier credentials. Fake, and never dialled — every test
        # that reaches a provider stubs the adapter — but present, because
        # several routes refuse an engine the deployment has not configured.
        "SIGNALWIRE_SPACE_URL": "example.signalwire.com",
        "SIGNALWIRE_PROJECT_ID": "00000000-0000-0000-0000-000000000000",
        "SIGNALWIRE_API_TOKEN": "PT_test_token",
    }
)

import pytest  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.db.base import Base  # noqa: E402
import app.models  # noqa: F401,E402  — registers every table
from app.models import BillingAccount, BillingMode, Plan, Role, Tenant, TenantStatus, User  # noqa: E402

#: The plan catalogue every test database starts with. Fixture values: tests
#: assert against these, never against whatever prices are on sale.
TEST_PLANS = (
    dict(code="free", name="Free", monthly_price=Decimal("0"), included_minutes=15,
         overage_per_minute=None, max_call_seconds=300, outbound_campaigns=False, is_default=True, sort_order=0),
    dict(code="starter", name="Starter", monthly_price=Decimal("59"), included_minutes=250,
         overage_per_minute=Decimal("0.25"), max_call_seconds=900, outbound_campaigns=False, sort_order=1),
    dict(code="growth", name="Growth", monthly_price=Decimal("159"), included_minutes=1000,
         overage_per_minute=Decimal("0.20"), max_call_seconds=1200, outbound_campaigns=True, sort_order=2),
)


def pay_from_credit(db, tenant_id: int) -> None:
    """Put an organisation where every connected minute is paid from credit:
    a plan with campaigns and an overage rate, and no included minutes. Each
    call then holds credit when it starts and settles on its real length."""
    from sqlalchemy import select

    from app.services import billing

    account = billing.get_account(db, tenant_id=tenant_id)
    account.mode = BillingMode.SELF_SERVE
    account.plan_id = db.execute(select(Plan.id).where(Plan.code == "growth")).scalar_one()
    account.included_minutes_override = 0
    db.flush()


def seed_plans(engine) -> None:
    with Session(engine) as session:
        session.add_all(Plan(**plan) for plan in TEST_PLANS)
        session.commit()


@pytest.fixture(scope="session")
def engine():
    if _TMP_DB.exists():
        _TMP_DB.unlink()
    eng = create_engine(f"sqlite:///{_TMP_DB}", future=True)

    @event.listens_for(eng, "connect")
    def _enforce_foreign_keys(dbapi_connection, _record):
        # SQLite ignores foreign keys unless asked; without this the suite
        # would pass while the real database rejected the same write.
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(eng)
    seed_plans(eng)
    yield eng
    eng.dispose()
    if _TMP_DB.exists():
        _TMP_DB.unlink()


@pytest.fixture
def db(engine) -> Session:
    """A session rolled back after each test, so cases cannot leak into each other."""
    connection = engine.connect()
    transaction = connection.begin()
    session = sessionmaker(bind=connection, future=True)()
    try:
        yield session
    finally:
        session.close()
        # A test that provoked an IntegrityError may already have unwound the
        # transaction; rolling back a dead one is not an error worth raising.
        if transaction.is_active:
            transaction.rollback()
        connection.close()


@pytest.fixture
def tenant_factory(db):
    counter = {"n": 0}

    def _make(name: str | None = None) -> Tenant:
        counter["n"] += 1
        index = counter["n"]
        tenant = Tenant(
            name=name or f"Tenant {index}",
            slug=f"tenant-{index}-{os.urandom(3).hex()}",
            status=TenantStatus.ACTIVE,
        )
        db.add(tenant)
        db.flush()
        # As every organisation that predates plans: invoiced, never blocked.
        # Billing tests put an organisation on a plan themselves.
        db.add(BillingAccount(tenant_id=tenant.id, mode=BillingMode.MANAGED))
        db.flush()
        return tenant

    return _make


@pytest.fixture
def user_factory(db):
    counter = {"n": 0}

    def _make(tenant: Tenant, role: Role = Role.AGENT, email: str | None = None) -> User:
        counter["n"] += 1
        user = User(
            tenant_id=tenant.id,
            email=email or f"user{counter['n']}-{os.urandom(3).hex()}@example.com",
            password_hash="x",
            full_name=f"User {counter['n']}",
            role=role,
            is_active=True,
        )
        db.add(user)
        db.flush()
        return user

    return _make


# ------------------------------------------------------------ HTTP client
# Shared by every suite that drives the API as a real client. The client
# commits through its own sessions, so the rollback-per-test `db` fixture
# cannot contain it; each test gets a fresh database file instead.
from types import SimpleNamespace  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker as _sessionmaker  # noqa: E402


@pytest.fixture
def api(tmp_path, monkeypatch):
    """A client and a session sharing one database, isolated per test.

    The client commits through its own sessions, so the rollback-per-test
    pattern used elsewhere cannot contain it; each test gets a fresh file
    instead, which also means these tests can run in any order.
    """
    from sqlalchemy import create_engine, event

    from app.core.config import settings as app_settings
    from app.db.base import Base
    from app.db.session import get_db
    # The FastAPI application under its own name: in this module `app` is the
    # package (imported above to register the tables), and `app.dependency_overrides`
    # on the package is exactly the AttributeError this comment prevents.
    from app.main import app as application

    monkeypatch.setattr(app_settings, "dialer_enabled", False)

    engine = create_engine(f"sqlite:///{tmp_path/'api.sqlite3'}", future=True)

    @event.listens_for(engine, "connect")
    def _foreign_keys(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    seed_plans(engine)
    Session = _sessionmaker(bind=engine, future=True)

    def _override():
        session = Session()
        try:
            yield session
        finally:
            session.close()

    application.dependency_overrides[get_db] = _override
    inspection_session = Session()
    try:
        with TestClient(application) as test_client:
            yield SimpleNamespace(client=test_client, db=inspection_session)
    finally:
        inspection_session.close()
        application.dependency_overrides.clear()
        engine.dispose()


@pytest.fixture
def client(api):
    return api.client


@pytest.fixture
def api_db(api):
    """A session on the same database the client writes through."""
    api.db.expire_all()
    return api.db





# The calling-hours law makes whether a campaign dials depend on the clock.
# Tests that expect a call to go out pin the dialer to a moment the law allows
# in every Australian zone: Wednesday 16 September 2026, 15:00 in Sydney,
# 13:00 in Perth and 11:30 on the Cocos Islands.
LAWFUL_NOW = _datetime(2026, 9, 16, 5, 0, tzinfo=_timezone.utc)


@pytest.fixture
def lawful_now(monkeypatch):
    from app.services import dialer

    monkeypatch.setattr(dialer, "utcnow", lambda: LAWFUL_NOW)
    return LAWFUL_NOW
