import atexit
import gc
import os
import shutil
import sys
import logging
import tempfile

logger = logging.getLogger("teakees.tests")

# Provision an isolated temporary directory per pytest session for SQLite & rate limits
_TEST_TEMP_DIR = tempfile.mkdtemp(prefix="teakees_test_db_")
TEST_DB_PATH = os.path.join(_TEST_TEMP_DIR, "test_crm.db")
TEST_RATE_DB_PATH = os.path.join(_TEST_TEMP_DIR, "test_rate_limits.db")

# Ensure test environment uses isolated SQLite DBs before loading application settings
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH}"
os.environ["RATE_LIMIT_DB_PATH"] = TEST_RATE_DB_PATH
os.environ["ENVIRONMENT"] = "testing"
os.environ["SECRET_KEY"] = "test-secret-key-for-automated-pytest-suite-32chars"

from typing import Generator
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import close_all_sessions, sessionmaker

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from app.core.security import create_access_token, get_password_hash
from app.database.base import Base
from app.database.session import engine as app_engine, get_db
from app.main import app
from app.models.models import SequenceCounter, User

TEST_DB_URL = f"sqlite:///{TEST_DB_PATH}"
test_engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False, "timeout": 30})


@event.listens_for(test_engine, "connect")
def _configure_test_sqlite_pragmas(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=30000")
    except Exception:
        pass
    finally:
        cursor.close()


TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def _cleanup_test_temp_dir() -> None:
    try:
        close_all_sessions()
    except Exception:
        pass
    for eng in (test_engine, app_engine):
        try:
            eng.dispose()
        except Exception:
            pass
    gc.collect()
    shutil.rmtree(_TEST_TEMP_DIR, ignore_errors=True)


atexit.register(_cleanup_test_temp_dir)

@pytest.fixture(scope="session", autouse=True)
def setup_test_db():
    Base.metadata.create_all(bind=test_engine)
    db = TestingSessionLocal()
    try:
        # Seed test admin & agent if not already inserted
        admin = db.query(User).filter(User.id == "test-admin-1").first()
        if not admin:
            admin = User(
                id="test-admin-1",
                name="Test Admin",
                email="admin@test.com",
                phone="+91 99999 11111",
                password_hash=get_password_hash("password123"),
                role="Admin",
                designation="Administrator",
                active=True,
            )
            db.add(admin)

        agent = db.query(User).filter(User.id == "test-agent-1").first()
        if not agent:
            agent = User(
                id="test-agent-1",
                name="Test Agent",
                email="agent@test.com",
                phone="+91 99999 22222",
                password_hash=get_password_hash("password123"),
                role="Agent",
                designation="Advisor",
                active=True,
            )
            db.add(agent)

        agent2 = db.query(User).filter(User.id == "test-agent-2").first()
        if not agent2:
            agent2 = User(
                id="test-agent-2",
                name="Test Agent Two",
                email="agent2@test.com",
                phone="+91 99999 33333",
                password_hash=get_password_hash("password123"),
                role="Agent",
                designation="Advisor",
                active=True,
            )
            db.add(agent2)

        telecaller = db.query(User).filter(User.id == "test-telecaller-1").first()
        if not telecaller:
            telecaller = User(
                id="test-telecaller-1",
                name="Test Telecaller",
                email="telecaller@test.com",
                phone="+91 99999 44444",
                password_hash=get_password_hash("password123"),
                role="Telecaller",
                designation="Telecaller",
                active=True,
            )
            db.add(telecaller)

        # Standard testate.in multi-agent accounts for isolation test suites
        testate_accounts = [
            ("usr-admin-testate", "Admin Testate", "admin@testate.in", "admin123", "Admin"),
            ("usr-agent1-testate", "Agent One", "agent1@testate.in", "agent123", "Agent"),
            ("usr-agent2-testate", "Agent Two", "agent2@testate.in", "agent123", "Agent"),
            ("usr-agent3-testate", "Agent Three", "agent3@testate.in", "agent123", "Agent"),
        ]
        for uid, uname, uemail, upass, urole in testate_accounts:
            existing = db.query(User).filter(User.email == uemail).first()
            if not existing:
                db.add(User(
                    id=uid,
                    name=uname,
                    email=uemail,
                    phone="+91 98470 00000",
                    password_hash=get_password_hash(upass),
                    role=urole,
                    designation=urole,
                    active=True,
                ))

        counters = [
            ("TAK", 0),
            ("SLR", 1000),
            ("LED", 1000),
            ("DL", 1000),
            ("ADV", 1000),
            ("INV", 1000),
            ("RNT", 1000),
        ]
        for pfx, val in counters:
            cnt = db.query(SequenceCounter).filter(SequenceCounter.prefix == pfx).first()
            if not cnt:
                db.add(SequenceCounter(prefix=pfx, current_value=val))

        db.commit()
    finally:
        db.close()

    try:
        yield
    finally:
        try:
            close_all_sessions()
            Base.metadata.drop_all(bind=test_engine)
        except Exception as exc:
            logger.warning(f"Error dropping test database tables: {exc}")
        finally:
            test_engine.dispose()
            app_engine.dispose()
            gc.collect()
            for suffix in ("", "-wal", "-shm"):
                for p in (f"{TEST_DB_PATH}{suffix}", f"{TEST_RATE_DB_PATH}{suffix}"):
                    if os.path.exists(p):
                        try:
                            os.remove(p)
                        except OSError as exc:
                            logger.warning(f"Failed to remove temporary SQLite artifact '{p}': {exc}")
            shutil.rmtree(_TEST_TEMP_DIR, ignore_errors=True)

@pytest.fixture
def db_session() -> Generator:
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()

@pytest.fixture
def client() -> Generator:
    from app.core.rate_limiter import login_limiter
    login_limiter.reset_all()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    login_limiter.reset_all()

@pytest.fixture
def admin_token() -> str:
    return create_access_token(subject="test-admin-1", extra_claims={"role": "Admin", "email": "admin@test.com"})

@pytest.fixture
def agent_token() -> str:
    return create_access_token(subject="test-agent-1", extra_claims={"role": "Agent", "email": "agent@test.com"})

@pytest.fixture
def admin_headers(admin_token) -> dict:
    return {"Authorization": f"Bearer {admin_token}"}

@pytest.fixture
def agent_headers(agent_token) -> dict:
    return {"Authorization": f"Bearer {agent_token}"}

@pytest.fixture
def agent2_token() -> str:
    return create_access_token(subject="test-agent-2", extra_claims={"role": "Agent", "email": "agent2@test.com"})

@pytest.fixture
def agent2_headers(agent2_token) -> dict:
    return {"Authorization": f"Bearer {agent2_token}"}

@pytest.fixture
def telecaller_token() -> str:
    return create_access_token(subject="test-telecaller-1", extra_claims={"role": "Telecaller", "email": "telecaller@test.com"})

@pytest.fixture
def telecaller_headers(telecaller_token) -> dict:
    return {"Authorization": f"Bearer {telecaller_token}"}

@pytest.fixture(scope="session", autouse=True)
def setup_test_uploads():
    import tempfile
    import shutil
    from app.core.config import settings

    temp_base = tempfile.mkdtemp(prefix="test_uploads_")
    test_pub = os.path.join(temp_base, "public")
    test_priv = os.path.join(temp_base, "private")
    os.makedirs(test_pub, exist_ok=True)
    os.makedirs(test_priv, exist_ok=True)

    orig_pub = settings.PUBLIC_UPLOAD_DIR
    orig_priv = settings.PRIVATE_UPLOAD_DIR

    settings.PUBLIC_UPLOAD_DIR = test_pub
    settings.PRIVATE_UPLOAD_DIR = test_priv

    yield test_pub, test_priv

    settings.PUBLIC_UPLOAD_DIR = orig_pub
    settings.PRIVATE_UPLOAD_DIR = orig_priv
    shutil.rmtree(temp_base, ignore_errors=True)
