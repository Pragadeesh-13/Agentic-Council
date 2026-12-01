"""
Adversarial empirical stress suite for Milestone 1 Gate 3.
Authored by challenger_m1_g3_1.

Focus:
1. Adversarial Null & Malformed Payload Testing across all POST endpoints:
   - /api/auth/login
   - /api/auth/signup
   - /api/auth/google
   - /api/round/begin
   - /api/config
   - /api/run
2. Verify /api/auth/login and /api/auth/signup return 400 Bad Request on null fields,
   and NEVER return 200 OK or 201 Created.
3. Verify that valid requests continue to work as expected.
4. Provider driver resilience against None / null message structures.
"""

import json
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.providers.mock_driver import MockDriver
from app.providers.anthropic_driver import format_anthropic_payload


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def auth_client():
    c = TestClient(app)
    # Perform login to obtain valid session token and cookie
    c.post("/api/auth/signup", json={'fullName': 'gate3_tester', 'email': 'gate3_tester@example.test', 'username': 'gate3_tester', 'password': 'password123', 'confirmPassword': 'password123'})
    login_res = c.post("/api/auth/login", json={"username": "gate3_tester", "password": "password123"})
    assert login_res.status_code == 200
    token = login_res.json()["idToken"]
    c.headers.update({"Authorization": f"Bearer {token}"})
    return c


# ---------------------------------------------------------------------------
# 1. /api/auth/login Adversarial Null & Malformed Payload Stress Tests
# ---------------------------------------------------------------------------
class TestLoginNullAndMalformedAdversarial:
    """
    Stress-tests /api/auth/login against permutations of null, empty, whitespace,
    type-juggling, malformed, and boundary payloads.
    MUST return 400 Bad Request and NEVER 200 OK for invalid or null inputs.
    """

    @pytest.mark.parametrize(
        "payload,desc",
        [
            ({"username": None, "password": None}, "both fields explicit None"),
            ({"username": None, "password": "valid_password_123"}, "username None, valid password"),
            ({"username": "valid_user", "password": None}, "valid username, password None"),
            ({"username": "", "password": ""}, "both fields empty strings"),
            ({"username": "   ", "password": "   "}, "both fields whitespace strings"),
            ({"username": "valid_user", "password": ""}, "valid username, empty password"),
            ({"username": "", "password": "valid_password_123"}, "empty username, valid password"),
            ({"username": "   ", "password": "valid_password_123"}, "whitespace username, valid password"),
            ({"username": False, "password": False}, "boolean False values"),
            ({"username": 0, "password": 0}, "numeric zero values"),
            ({}, "completely empty dictionary"),
            ({"user": "alice", "pass": "secret"}, "wrong field names"),
            ({"username": None, "password": ""}, "None username, empty password"),
            ({"username": "", "password": None}, "empty username, None password"),
            ({"username": "\t\n\r", "password": "valid_password_123"}, "tab/newline username"),
        ],
    )
    def test_login_null_and_empty_permutations_return_400(self, client, payload, desc):
        res = client.post("/api/auth/login", json=payload)
        assert res.status_code == 400, (
            f"VULNERABILITY [{desc}]: expected 400 Bad Request, got {res.status_code}. "
            f"Response body: {res.text}"
        )
        data = res.json()
        assert data.get("ok") is False
        assert "error" in data

    @pytest.mark.parametrize(
        "raw_body,desc",
        [
            ("null", "JSON literal null"),
            ("12345", "JSON literal integer"),
            ("3.14159", "JSON literal float"),
            ("true", "JSON literal boolean true"),
            ("false", "JSON literal boolean false"),
            ('["username", "password"]', "JSON array"),
            ('"just a string"', "JSON string"),
            ("{unquoted_key: 1}", "Malformed JSON - unquoted key"),
            ('{"username": "test",', "Malformed JSON - truncated"),
            ('{"username": "test", "password": "pw",}', "Malformed JSON - trailing comma"),
            ("", "Empty raw string"),
            ("   \n\t  ", "Whitespace only raw body"),
            (">>>not json<<<", "Arbitrary non-JSON text"),
        ],
    )
    def test_login_malformed_and_non_dict_bodies_return_400(self, client, raw_body, desc):
        res = client.post(
            "/api/auth/login",
            content=raw_body,
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400, (
            f"VULNERABILITY [{desc}]: expected 400 Bad Request, got {res.status_code}. "
            f"Response: {res.text}"
        )
        data = res.json()
        assert data.get("ok") is False

    def test_login_valid_credentials_succeeds(self, client):
        """
        Verify that a valid login payload succeeds with 200 OK, returns session token,
        and sets session cookie.
        """
        valid_payload = {"username": "gate3_adversarial_user", "password": "RobustPassword#2026"}
        client.post("/api/auth/signup", json={'fullName': 'gate3_adversarial_user', 'email': 'gate3_adversarial_user@example.test', 'username': 'gate3_adversarial_user', 'password': 'RobustPassword#2026', 'confirmPassword': 'RobustPassword#2026'})
        res = client.post("/api/auth/login", json=valid_payload)
        assert res.status_code == 200
        data = res.json()
        assert data.get("ok") is True
        assert len(data["idToken"]) >= 32
        assert data.get("user", {}).get("username") == "gate3_adversarial_user"
        assert "__session" in res.cookies


# ---------------------------------------------------------------------------
# 2. /api/auth/signup Adversarial Null & Malformed Payload Stress Tests
# ---------------------------------------------------------------------------
class TestSignupNullAndMalformedAdversarial:
    """
    Stress-tests /api/auth/signup against permutations of null, empty, whitespace,
    malformed, short password, mismatch, and boundary payloads.
    MUST return 400 Bad Request and NEVER 201 Created for invalid or null inputs.
    """

    @pytest.mark.parametrize(
        "payload,desc",
        [
            (
                {
                    "fullName": None,
                    "email": "test@example.com",
                    "username": "testuser",
                    "password": "Password123!",
                    "confirmPassword": "Password123!",
                },
                "fullName is None",
            ),
            (
                {
                    "fullName": "Test User",
                    "email": None,
                    "username": "testuser",
                    "password": "Password123!",
                    "confirmPassword": "Password123!",
                },
                "email is None",
            ),
            (
                {
                    "fullName": "Test User",
                    "email": "test@example.com",
                    "username": None,
                    "password": "Password123!",
                    "confirmPassword": "Password123!",
                },
                "username is None",
            ),
            (
                {
                    "fullName": "Test User",
                    "email": "test@example.com",
                    "username": "testuser",
                    "password": None,
                    "confirmPassword": "Password123!",
                },
                "password is None",
            ),
            (
                {
                    "fullName": "Test User",
                    "email": "test@example.com",
                    "username": "testuser",
                    "password": "Password123!",
                    "confirmPassword": None,
                },
                "confirmPassword is None",
            ),
            (
                {
                    "fullName": None,
                    "email": None,
                    "username": None,
                    "password": None,
                    "confirmPassword": None,
                },
                "all fields None",
            ),
            (
                {
                    "fullName": "   ",
                    "email": "test@example.com",
                    "username": "testuser",
                    "password": "Password123!",
                    "confirmPassword": "Password123!",
                },
                "fullName whitespace",
            ),
            (
                {
                    "fullName": "Test User",
                    "email": "   ",
                    "username": "testuser",
                    "password": "Password123!",
                    "confirmPassword": "Password123!",
                },
                "email whitespace",
            ),
            (
                {
                    "fullName": "Test User",
                    "email": "test@example.com",
                    "username": "   ",
                    "password": "Password123!",
                    "confirmPassword": "Password123!",
                },
                "username whitespace",
            ),
            (
                {
                    "fullName": "Test User",
                    "email": "test@example.com",
                    "username": "testuser",
                    "password": "123",
                    "confirmPassword": "123",
                },
                "password under 6 characters",
            ),
            (
                {
                    "fullName": "Test User",
                    "email": "test@example.com",
                    "username": "testuser",
                    "password": "Password123!",
                    "confirmPassword": "MismatchPassword456!",
                },
                "passwords do not match",
            ),
            ({}, "completely empty dictionary"),
            (
                {
                    "fullName": False,
                    "email": False,
                    "username": False,
                    "password": "Password123!",
                    "confirmPassword": "Password123!",
                },
                "boolean False fields",
            ),
        ],
    )
    def test_signup_null_and_boundary_permutations_return_400(self, client, payload, desc):
        res = client.post("/api/auth/signup", json=payload)
        assert res.status_code == 400, (
            f"VULNERABILITY [{desc}]: expected 400 Bad Request, got {res.status_code}. "
            f"Response body: {res.text}"
        )
        data = res.json()
        assert data.get("ok") is False

    @pytest.mark.parametrize(
        "raw_body,desc",
        [
            ("null", "JSON literal null"),
            ("99999", "JSON integer"),
            ("[]", "Empty JSON array"),
            ('"not a dict"', "JSON string"),
            ("{bad_json: 123}", "Malformed JSON syntax"),
            ("", "Empty raw string"),
        ],
    )
    def test_signup_malformed_and_non_dict_bodies_return_400(self, client, raw_body, desc):
        res = client.post(
            "/api/auth/signup",
            content=raw_body,
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400, (
            f"VULNERABILITY [{desc}]: expected 400 Bad Request, got {res.status_code}. "
            f"Response body: {res.text}"
        )
        assert res.json().get("ok") is False

    def test_signup_valid_payload_succeeds(self, client):
        """
        Verify that a completely valid signup payload succeeds with 201 Created.
        """
        valid_payload = {
            "fullName": "Adversarial Valid User",
            "email": "valid_gate3@example.com",
            "username": "gate3_valid_user",
            "password": "ValidStrongPassword123!",
            "confirmPassword": "ValidStrongPassword123!",
        }
        res = client.post("/api/auth/signup", json=valid_payload)
        assert res.status_code == 201
        data = res.json()
        assert data.get("ok") is True
        assert data.get("message") == "Account created successfully"


# ---------------------------------------------------------------------------
# 3. /api/auth/google Adversarial Null & Malformed Payload Stress Tests
# ---------------------------------------------------------------------------
class TestGoogleAuthNullAndMalformedAdversarial:
    """
    Stress-tests /api/auth/google against permutations of null, empty, whitespace,
    malformed, and valid payloads.
    """

    @pytest.mark.parametrize(
        "payload,desc",
        [
            ({"idToken": None}, "idToken is None"),
            ({"idToken": ""}, "idToken is empty"),
            ({"idToken": "   "}, "idToken is whitespace"),
            ({}, "empty object"),
            ({"idToken": False}, "idToken is False"),
            ({"idToken": 0}, "idToken is 0"),
        ],
    )
    def test_google_auth_null_and_empty_idtoken_returns_400(self, client, payload, desc):
        res = client.post("/api/auth/google", json=payload)
        assert res.status_code == 400, f"Expected 400 on [{desc}], got {res.status_code}: {res.text}"
        assert res.json().get("ok") is False

    @pytest.mark.parametrize(
        "raw_body,desc",
        [
            ("null", "JSON literal null"),
            ("[]", "JSON list"),
            ("malformed", "Non-json text"),
            ("", "Empty body"),
        ],
    )
    def test_google_auth_malformed_returns_400(self, client, raw_body, desc):
        res = client.post(
            "/api/auth/google",
            content=raw_body,
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400
        assert res.json().get("ok") is False

    @pytest.mark.usefixtures("verified_firebase_accounts")
    def test_google_auth_valid_payload_with_null_optionals_succeeds(self, client):
        """
        idToken is valid, but optional fields (email, displayName, photoURL) are None.
        Should handle defaults gracefully and return 200 OK.
        """
        payload = {
            "idToken": "google_token_with_null_optionals_test",
            "email": None,
            "displayName": None,
            "photoURL": None,
        }
        res = client.post("/api/auth/google", json=payload)
        assert res.status_code == 200
        data = res.json()
        assert data.get("ok") is True
        assert len(data["idToken"]) >= 32
        assert data.get("user", {}).get("email") == "user@gmail.com"
        assert data.get("user", {}).get("fullName") == "Google User"


# ---------------------------------------------------------------------------
# 4. /api/round/begin Adversarial Null & Malformed Payload Stress Tests
# ---------------------------------------------------------------------------
class TestRoundBeginNullAndMalformedAdversarial:
    """
    Stress-tests /api/round/begin against null, non-dict, malformed,
    and invalid round identifiers.
    """

    def test_round_begin_unauthenticated_returns_401(self, client):
        res = client.post("/api/round/begin", json={"round": 1})
        assert res.status_code == 401
        assert res.json().get("ok") is False

    @pytest.mark.parametrize(
        "payload,desc",
        [
            ({"round": None}, "round is None"),
            ({"round": ""}, "round is empty string"),
            ({"round": "   "}, "round is whitespace string"),
            ({"round": -1}, "round is negative integer"),
            ({"round": -100}, "round is large negative integer"),
            ({"round": True}, "round is boolean True"),
            ({"round": False}, "round is boolean False"),
            ({"round": "invalid_round_string"}, "round is non-numeric string"),
            ({"round": []}, "round is empty list"),
            ({"round": {}}, "round is empty dict"),
            ({}, "empty object"),
            ({"wrong_key": 1}, "missing 'round' key"),
        ],
    )
    def test_round_begin_invalid_rounds_return_400(self, auth_client, payload, desc):
        res = auth_client.post("/api/round/begin", json=payload)
        assert res.status_code == 400, f"Expected 400 for [{desc}], got {res.status_code}: {res.text}"
        assert res.json().get("ok") is False

    @pytest.mark.parametrize(
        "raw_body,desc",
        [
            ("null", "JSON literal null"),
            ("123", "JSON integer"),
            ("['round', 1]", "JSON array"),
            ("broken-json{", "Malformed syntax"),
            ("", "Empty body"),
        ],
    )
    def test_round_begin_malformed_and_non_dict_return_400(self, auth_client, raw_body, desc):
        res = auth_client.post(
            "/api/round/begin",
            content=raw_body,
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400
        assert res.json().get("ok") is False

    def test_round_begin_valid_round_succeeds(self, auth_client):
        """
        A valid non-negative integer or string integer round number succeeds with 200 OK.
        """
        res0 = auth_client.post("/api/round/begin", json={"round": 0})
        assert res0.status_code == 200
        assert res0.json().get("ok") is True
        assert res0.json().get("round") == 0

        res1 = auth_client.post("/api/round/begin", json={"round": 1})
        assert res1.status_code == 200
        assert res1.json().get("ok") is True
        assert res1.json().get("round") == 1

        res2 = auth_client.post("/api/round/begin", json={"round": "2"})
        assert res2.status_code == 200
        assert res2.json().get("ok") is True
        assert res2.json().get("round") == 2


# ---------------------------------------------------------------------------
# 5. /api/config Adversarial Null & Malformed Payload Stress Tests
# ---------------------------------------------------------------------------
class TestConfigNullAndMalformedAdversarial:
    """
    Stress-tests /api/config against null, non-dict, malformed,
    and invalid provider values.
    """

    def test_config_unauthenticated_returns_401(self, client):
        res = client.post("/api/config", json={"provider": "mock"})
        assert res.status_code == 401
        assert res.json().get("ok") is False

    @pytest.mark.parametrize(
        "raw_body,desc",
        [
            ("null", "JSON literal null"),
            ("123", "JSON integer"),
            ("[]", "JSON array"),
            ('{"provider": "mock",', "Incomplete JSON"),
            ("", "Empty raw string"),
        ],
    )
    def test_config_malformed_and_non_dict_return_400(self, auth_client, raw_body, desc):
        res = auth_client.post(
            "/api/config",
            content=raw_body,
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 400
        assert res.json().get("ok") is False

    def test_config_unsupported_provider_returns_400(self, auth_client):
        res = auth_client.post("/api/config", json={"provider": "non_existent_provider_xyz"})
        assert res.status_code == 400
        assert res.json().get("ok") is False
        assert "Unsupported provider" in res.json().get("error", "")

    def test_config_null_fields_fall_back_safely(self, auth_client):
        """
        Posting null provider/model/apiKey/baseUrl should safely fallback to session config
        without throwing unhandled exceptions.
        """
        res = auth_client.post("/api/config", json={
            "provider": None,
            "model": None,
            "apiKey": None,
            "baseUrl": None,
        })
        assert res.status_code == 200
        data = res.json()
        assert data.get("ok") is True
        assert isinstance(data.get("provider"), str)

    def test_config_valid_mock_provider_succeeds(self, auth_client):
        res = auth_client.post("/api/config", json={
            "provider": "mock",
            "model": "mock-model-v1",
        })
        assert res.status_code == 200
        data = res.json()
        assert data.get("ok") is True
        assert data.get("provider") == "mock"
        assert data.get("model") == "mock-model-v1"


# ---------------------------------------------------------------------------
# 6. /api/run Adversarial Null & Malformed Payload Stress Tests
# ---------------------------------------------------------------------------
class TestRunNullAndMalformedAdversarial:
    """
    Stress-tests /api/run against null, empty, whitespace query payloads,
    and invalid providers.
    """

    def test_run_unauthenticated_returns_401(self, client):
        res = client.post("/api/run", json={"query": "test query"})
        assert res.status_code == 401
        assert res.json().get("ok") is False

    @pytest.mark.parametrize(
        "payload,desc",
        [
            ({"query": None}, "query is None"),
            ({"query": ""}, "query is empty string"),
            ({"query": "   "}, "query is whitespace string"),
            ({}, "empty object with no query"),
            ({"query": None, "provider": "mock"}, "query None with mock provider"),
            ({"query": "   \n\t  "}, "whitespace and newlines query"),
        ],
    )
    def test_run_null_and_empty_queries_return_400(self, auth_client, payload, desc):
        res = auth_client.post("/api/run", json=payload)
        assert res.status_code == 400, f"Expected 400 for [{desc}], got {res.status_code}: {res.text}"
        assert res.json().get("ok") is False
        assert "Policy details have not been entered" in res.json().get("error", "")

    def test_run_unsupported_provider_returns_400(self, auth_client):
        res = auth_client.post("/api/run", json={
            "query": "Valid energy policy query",
            "provider": "unsupported_llm_provider_xyz",
        })
        assert res.status_code == 400
        assert res.json().get("ok") is False
        assert "Unsupported provider" in res.json().get("error", "")

    def test_run_missing_api_key_for_keyed_provider_returns_400(self, auth_client):
        """
        OpenAI requires an API key. If none provided and vault has none, return 400.
        """
        res = auth_client.post("/api/run", json={
            "query": "Valid test policy query",
            "provider": "openai",
            "model": "gpt-4o",
            "apiKey": "",
        })
        assert res.status_code == 400
        assert res.json().get("ok") is False
        assert "API key" in res.json().get("error", "")


# ---------------------------------------------------------------------------
# 7. Driver Resilience to None / Malformed Message Contents
# ---------------------------------------------------------------------------
class TestDriverResilienceToNone:
    """
    Verifies that provider drivers never raise TypeError when message content is None.
    """

    def test_mock_driver_none_content_resilience(self):
        driver = MockDriver()
        # Message with explicit None content
        messages = [
            {"role": "system", "content": None},
            {"role": "user", "content": None},
            {"role": "user", "content": "What is the policy?"},
        ]
        resp = driver._determine_response(messages)
        assert isinstance(resp, str)
        assert len(resp) > 0

    def test_anthropic_payload_none_content_resilience(self):
        messages = [
            {"role": "system", "content": None},
            {"role": "user", "content": None},
            {"role": "assistant", "content": "previous thought"},
            {"role": "user", "content": "proceed"},
        ]
        payload = format_anthropic_payload(messages)
        assert isinstance(payload, dict)
        assert "messages" in payload
        # When system content is None / empty, system is omitted from top-level
        assert "system" not in payload
        # The first user message had content None, which formats to ""
        assert payload["messages"][0]["content"] == ""

    def test_anthropic_payload_with_system_content(self):
        messages = [
            {"role": "system", "content": "You are a policy simulator"},
            {"role": "user", "content": "Hello"},
        ]
        payload = format_anthropic_payload(messages)
        assert payload.get("system") == "You are a policy simulator"
        assert payload["messages"][0]["content"] == "Hello"
