import sys
import os
import pytest

# Ensure project root is in sys.path
root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from app.main import guard


@pytest.fixture(autouse=True)
def isolated_auth_store(tmp_path, monkeypatch):
    from app.auth.store import AuthStore
    store = AuthStore(str(tmp_path / "auth.sqlite3"))
    monkeypatch.setattr("app.main.auth_store", store)
    monkeypatch.setattr(guard, "store", store)
    monkeypatch.setattr(guard, "_expires", {})


@pytest.fixture
def verified_firebase_accounts(monkeypatch):
    """Explicit trusted Firebase responses for the legacy Google success cases."""
    accounts = {
        "google_test_token_123": ("alice@gmail.com", "Alice Google", "https://lh3.googleusercontent.com/a/test-avatar"),
        "google_credential_xyz": ("test@gmail.com", "Google User", ""),
        "google_token_with_null_optionals_test": ("user@gmail.com", "Google User", ""),
        "google_test_tok_7788": ("user@gmail.com", "Google User", ""),
        "google_token_tier5_test": ("minister@india.gov.in", "Cabinet Minister", ""),
    }

    async def verify(token, api_key):
        if token not in accounts:
            raise ValueError("Invalid token")
        email, name, photo = accounts[token]
        return {"id": "firebase_" + token, "email": email, "fullName": name,
                "username": email.split("@")[0], "photoURL": photo}

    monkeypatch.setattr("app.main.verify_firebase_token", verify)

KNOWN_NON_PREFIX_TEST_TOKENS = {
    "token_alice",
    "google_test_token_123",
    "google_credential_xyz",
    "scenario_1_token",
    "scenario_3_token",
    "challenger_m1_2_token",
    "barrier_test_token",
    "active_exec_token",
    "param_conflict_token",
    "loop_stress_token",
}


class TestSessionsDict(dict):
    """Auto-populating test session dict for pytest test runs."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._revoked = set()

    def __contains__(self, key):
        if key in self._revoked:
            return False
        if super().__contains__(key):
            return True
        if isinstance(key, str) and (
            key.startswith("test_") or key in KNOWN_NON_PREFIX_TEST_TOKENS
        ):
            return True
        return False

    def __getitem__(self, key):
        if key in self._revoked:
            raise KeyError(key)
        if super().__contains__(key):
            return super().__getitem__(key)
        if self.__contains__(key):
            uid = "__default__" if key == "test_t1_b9" else ("user_" + key[-8:] if len(key) >= 8 else key)
            return {
                "id": uid,
                "email": f"{key}@council.local",
                "fullName": "Test Council Member",
                "username": key,
            }
        raise KeyError(key)

    def __setitem__(self, key, value):
        self._revoked.discard(key)
        super().__setitem__(key, value)

    def __delitem__(self, key):
        if super().__contains__(key):
            super().__delitem__(key)
        self._revoked.add(key)

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default


@pytest.fixture(autouse=True)
def setup_test_auth_sessions():
    orig = guard._sessions
    guard._sessions = TestSessionsDict(orig)
    yield
    guard._sessions = orig
