import atexit
import os
import shutil
import sys
import tempfile

# Ensure backend directory is in sys.path
backend_dir = os.path.join(os.path.dirname(__file__), "backend")
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

_ROOT_TEST_DIR = tempfile.mkdtemp(prefix="teakees_root_test_")
atexit.register(lambda: shutil.rmtree(_ROOT_TEST_DIR, ignore_errors=True))

# Ensure required test environment variables point strictly to isolated temporary files
os.environ.setdefault("DATABASE_URL", f"sqlite:///{os.path.join(_ROOT_TEST_DIR, 'root_test_crm.db')}")
os.environ.setdefault("SECRET_KEY", "8vdK-jIHsfSNTCXAFjT3-9Lp8-ZSzrpybnTowkSvU6HnXjNZhKKqCy6Vw2kyXjn6")
os.environ.setdefault("ENVIRONMENT", "testing")
os.environ.setdefault("RATE_LIMIT_DB_PATH", os.path.join(_ROOT_TEST_DIR, "root_test_rate_limits.db"))

import pytest

@pytest.fixture(autouse=True)
def clean_rate_limits_around_tests():
    try:
        from app.core.rate_limiter import login_limiter
        login_limiter.reset_all()
    except Exception:
        pass
    yield
    try:
        from app.core.rate_limiter import login_limiter
        login_limiter.reset_all()
    except Exception:
        pass
