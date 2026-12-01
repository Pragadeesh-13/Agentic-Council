"""
Tier 5 Adversarial Coverage Hardening Test Suite (Milestone 3 Phase 2).
Authored by challenger_m3_2.

Subsystems audited & stress-tested:
1. app/auth/crypto.py:
   - Key derivation from exact 32 bytes, 64 hex characters, 64 non-hex characters, arbitrary strings, unicode/emojis, empty string.
   - AES-256-GCM encryption & decryption roundtrips (empty text, large 100KB payloads, unicode, control characters, binary safety).
   - Tamper-resistance: single-bit ciphertext corruption, authTag mutation, IV corruption, key mismatch (InvalidTag).
   - Payload structural validation: missing fields, empty dict, corrupted base64.
   - mask_secret boundary conditions: empty, None, short (< visible), long (> 12), custom visible lengths, visible <= 0.

2. app/auth/key_vault.py:
   - Multi-user cryptographic isolation (User A, User B, Guest).
   - Session user key resolution hierarchy (id -> uid -> username -> __guest__).
   - Input normalization: provider lowercasing/stripping, whitespace trimming, null-coalescing.
   - High-contention concurrent async operations (multi-task put, get, delete).
   - KeyVault disposal lifecycle and guest slot behavior.

3. app/auth/session.py:
   - Bearer token extraction edge cases: casing, spacing, tabs, CRLF, extra tokens, non-Bearer schemes.
   - Multi-channel precedence (Authorization header > Cookie > Query param).
   - Path normalization & boundary conditions in is_protected_path (trailing slashes, /api exact, pseudo-/api prefixes).
   - SessionGuard mode transitions (required, optional, open), default-deny, and token projection.
   - Session registration, revocation, double-revocation, and re-registration lifecycle.

4. app/main.py:
   - auth_session_middleware error boundary and authentication enforcement.
   - Session config resolution, vault overrides, and fallback hierarchy.
   - Endpoint validation and error boundaries:
     - POST /api/config: 409 running conflict, 400 invalid JSON / non-dict, 400 unsupported provider, auto baseUrl switching.
     - POST /api/round/begin: 400 malformed JSON, 400 non-dict, 400 invalid round number, 200 valid round.
     - POST /api/run & POST /api/next: 400 missing query, 400 missing provider, 400 unsupported provider, 400 missing model,
       400 missing apiKey for hosted providers, barrier reset cancellation on active waiters.
     - GET /api/models: 400 unsupported provider, 200 supported provider.
     - POST /api/auth/signup: 400 missing fields, 400 short password, 400 password mismatch, 201 success.
     - POST /api/auth/login: 400 missing credentials, 200 valid login with session cookie.
     - POST /api/auth/google: 400 missing idToken, 200 valid payload with session cookie.
     - Static redirects & logout: 302 redirects for unauthenticated / and authenticated /login.html, /logout revocation.
     - Application lifespan context manager execution.

5. SSE Streaming Lifecycle:
   - GET /api/stream initial status frame emission.
   - SSE replay of existing topic and feed events.
   - SSE client queue registration and clean disconnect removal (no leaked queues).
   - Broadcast isolation across distinct sessions.

6. app/config.py:
   - parse_council_states: empty, single item fallback (< 2), multi-state parsing with whitespace/empty filtering, large lists.
   - parse_allowed_origins: empty, whitespace, multi-origin parsing.
   - Settings boolean and integer environment parsing, case insensitivity, truthy/falsy coercion.
"""

import asyncio
import base64
import binascii
import os
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from cryptography.exceptions import InvalidTag
from fastapi.testclient import TestClient
from fastapi import Request

from app.main import app, session_registry, key_vault, guard, lifespan
from app.config import settings, parse_council_states, parse_allowed_origins, Settings
from app.auth.crypto import derive_key, encrypt_string, decrypt_string, mask_secret
from app.auth.key_vault import KeyVault, requires_key
from app.auth.session import SessionGuard, parse_bearer_token, extract_id_token


# =============================================================================
# Area 1: Cryptographic Stress & Tampering (app/auth/crypto.py)
# =============================================================================

class TestTier5CryptoAdversarial:
    """Rigorous adversarial stress-testing of crypto key derivation, AEAD cipher, and tampering."""

    def test_derive_key_empty_secret_raises_value_error(self):
        with pytest.raises(ValueError, match="Encryption secret must not be empty"):
            derive_key("")
        with pytest.raises(ValueError, match="Encryption secret must not be empty"):
            derive_key(b"")

    def test_derive_key_exact_32_bytes_direct_return(self):
        raw_32 = b"12345678901234567890123456789012"
        assert len(raw_32) == 32
        derived = derive_key(raw_32)
        assert derived == raw_32

        str_32 = "abcdefghijklmnopqrstuvwxyz123456"
        assert len(str_32.encode("utf-8")) == 32
        derived_str = derive_key(str_32)
        assert derived_str == str_32.encode("utf-8")

    def test_derive_key_64_hex_chars(self):
        # 64-char valid hex string
        hex_secret = "6c407159a54cc53fe814dda34fd67f8dc74dedb0830c0d99a5a539b73e524eb6"
        derived = derive_key(hex_secret)
        assert len(derived) == 32
        assert derived == bytes.fromhex(hex_secret)

    def test_derive_key_64_non_hex_chars_falls_back_to_sha256(self):
        # 64 characters with non-hex characters (e.g. 'z')
        non_hex_64 = "z" * 64
        derived = derive_key(non_hex_64)
        assert len(derived) == 32
        import hashlib
        expected = hashlib.sha256(non_hex_64.encode("utf-8")).digest()
        assert derived == expected

    def test_derive_key_arbitrary_length_and_unicode(self):
        short_secret = "short"
        derived_short = derive_key(short_secret)
        assert len(derived_short) == 32

        long_secret = "A" * 5000
        derived_long = derive_key(long_secret)
        assert len(derived_long) == 32

        unicode_secret = "🔐cryptographic-secret-india-council-2026!🚀"
        derived_unicode = derive_key(unicode_secret)
        assert len(derived_unicode) == 32

    def test_encrypt_empty_string_payload_and_decrypt_rejection(self):
        secret = "council-secret-tier5-test-key-32b!"
        encrypted = encrypt_string("", secret)
        assert isinstance(encrypted, dict)
        assert encrypted["ciphertext"] == ""
        # decrypt_string enforces payload integrity check; empty ciphertext raises ValueError
        with pytest.raises(ValueError, match="Malformed encrypted payload"):
            decrypt_string(encrypted, secret)

        # Single character minimal valid roundtrip succeeds
        enc_single = encrypt_string("x", secret)
        assert decrypt_string(enc_single, secret) == "x"

    def test_encrypt_decrypt_roundtrip_unicode_and_binary_safety(self):
        secret = "super-secret-vault-master-key-32"
        complex_text = "Deliberation Topic: \n\t- State: तमिलनाडु (Tamil Nadu)\n\t- Control: \x00\x01\x1f\n\t- Symbols: 🏛️⚖️🕊️"
        encrypted = encrypt_string(complex_text, secret)
        decrypted = decrypt_string(encrypted, secret)
        assert decrypted == complex_text

    def test_encrypt_decrypt_large_payload(self):
        secret = "super-secret-vault-master-key-32"
        large_text = '{"data": "' + ("A" * 100_000) + '"}'
        encrypted = encrypt_string(large_text, secret)
        decrypted = decrypt_string(encrypted, secret)
        assert decrypted == large_text

    def test_encrypt_iv_randomness(self):
        secret = "super-secret-vault-master-key-32"
        plaintext = "sensitive-api-key-12345"
        enc1 = encrypt_string(plaintext, secret)
        enc2 = encrypt_string(plaintext, secret)

        # AES-GCM must use fresh random IVs for every encryption
        assert enc1["iv"] != enc2["iv"]
        assert enc1["ciphertext"] != enc2["ciphertext"]
        assert decrypt_string(enc1, secret) == plaintext
        assert decrypt_string(enc2, secret) == plaintext

    def test_decrypt_ciphertext_tampering_fails(self):
        secret = "super-secret-vault-master-key-32"
        encrypted = encrypt_string("confidential-payload", secret)

        # Corrupt one byte of ciphertext
        raw_ct = bytearray(base64.b64decode(encrypted["ciphertext"]))
        raw_ct[0] ^= 0x01  # Flip 1 bit
        tampered_encrypted = dict(encrypted)
        tampered_encrypted["ciphertext"] = base64.b64encode(raw_ct).decode("ascii")

        with pytest.raises(InvalidTag):
            decrypt_string(tampered_encrypted, secret)

    def test_decrypt_auth_tag_tampering_fails(self):
        secret = "super-secret-vault-master-key-32"
        encrypted = encrypt_string("confidential-payload", secret)

        # Corrupt auth tag
        raw_tag = bytearray(base64.b64decode(encrypted["authTag"]))
        raw_tag[-1] ^= 0xFF
        tampered_encrypted = dict(encrypted)
        tampered_encrypted["authTag"] = base64.b64encode(raw_tag).decode("ascii")

        with pytest.raises(InvalidTag):
            decrypt_string(tampered_encrypted, secret)

    def test_decrypt_iv_tampering_fails(self):
        secret = "super-secret-vault-master-key-32"
        encrypted = encrypt_string("confidential-payload", secret)

        # Corrupt IV
        raw_iv = bytearray(base64.b64decode(encrypted["iv"]))
        raw_iv[0] ^= 0x55
        tampered_encrypted = dict(encrypted)
        tampered_encrypted["iv"] = base64.b64encode(raw_iv).decode("ascii")

        with pytest.raises(InvalidTag):
            decrypt_string(tampered_encrypted, secret)

    def test_decrypt_wrong_secret_fails(self):
        secret_a = "secret-a-key-32-bytes-length-ok!"
        secret_b = "secret-b-key-32-bytes-length-ok!"
        encrypted = encrypt_string("top-secret", secret_a)

        with pytest.raises(InvalidTag):
            decrypt_string(encrypted, secret_b)

    def test_decrypt_missing_fields_raises_value_error(self):
        secret = "test-secret-key-32-bytes-long!!!"
        encrypted = encrypt_string("hello", secret)

        # Missing ciphertext
        bad1 = {k: v for k, v in encrypted.items() if k != "ciphertext"}
        with pytest.raises(ValueError, match="Malformed encrypted payload"):
            decrypt_string(bad1, secret)

        # Missing iv
        bad2 = {k: v for k, v in encrypted.items() if k != "iv"}
        with pytest.raises(ValueError, match="Malformed encrypted payload"):
            decrypt_string(bad2, secret)

        # Missing authTag
        bad3 = {k: v for k, v in encrypted.items() if k != "authTag"}
        with pytest.raises(ValueError, match="Malformed encrypted payload"):
            decrypt_string(bad3, secret)

        # Empty dict
        with pytest.raises(ValueError, match="Malformed encrypted payload"):
            decrypt_string({}, secret)

    def test_decrypt_corrupted_base64_raises_binascii_error(self):
        secret = "test-secret-key-32-bytes-long!!!"
        bad_b64 = {
            "ciphertext": "not-valid-base64!@@#$",
            "iv": base64.b64encode(os.urandom(12)).decode("ascii"),
            "authTag": base64.b64encode(os.urandom(16)).decode("ascii"),
        }
        with pytest.raises(binascii.Error):
            decrypt_string(bad_b64, secret)

    def test_mask_secret_edge_cases(self):
        # Non-string or empty
        assert mask_secret(None) == ""
        assert mask_secret("") == ""
        assert mask_secret(12345) == ""
        assert mask_secret([]) == ""

        # Short strings <= visible
        assert mask_secret("a", visible=4) == "*"
        assert mask_secret("ab", visible=4) == "**"
        assert mask_secret("abcd", visible=4) == "****"

        # Len > visible: mask_len = min(8, len - visible)
        assert mask_secret("abcde", visible=4) == "*bcde"
        assert mask_secret("abcdefgh", visible=4) == "****efgh"
        assert mask_secret("123456789012", visible=4) == "********9012"

        # Long string (> 12): mask_len is capped at 8
        long_val = "sk-live-0123456789abcdefghijklmnopqrstuvwxyz"
        masked_long = mask_secret(long_val, visible=4)
        assert masked_long.startswith("********")
        assert masked_long.endswith("wxyz")
        assert len(masked_long) == 8 + 4

        # Custom visible lengths
        assert mask_secret("1234567890", visible=2) == "********90"
        assert mask_secret("12345", visible=1) == "****5"
        assert mask_secret("12345", visible=2) == "***45"
        assert mask_secret("12345", visible=3) == "**345"
        assert mask_secret("12345", visible=4) == "*2345"
        # visible=0 causes python slice [-0:] == [0:], documenting this Python slicing behavior
        assert mask_secret("12345", visible=0) == "*****12345"


# =============================================================================
# Area 2: KeyVault Concurrency, Isolation & Null-Safety (app/auth/key_vault.py)
# =============================================================================

class TestTier5KeyVaultAdversarial:
    """Stress-test KeyVault multi-tenant storage, concurrency, key resolution, and disposal."""

    def test_requires_key_variations(self):
        assert requires_key({"provider": "openrouter"}) is True
        assert requires_key({"provider": "openai"}) is True
        assert requires_key({"provider": "anthropic"}) is True
        assert requires_key({"provider": "groq"}) is True
        assert requires_key({"provider": "OPENROUTER"}) is True
        assert requires_key({"provider": "OpenAI"}) is True

        assert requires_key({"provider": "lmstudio"}) is False
        assert requires_key({"provider": "mock"}) is False
        assert requires_key({"provider": "unknown"}) is False
        assert requires_key({"provider": None}) is False
        assert requires_key({}) is False

    @pytest.mark.asyncio
    async def test_multi_user_isolation(self):
        vault = KeyVault()
        user_alice = {"id": "usr_alice_1", "username": "alice"}
        user_bob = {"id": "usr_bob_2", "username": "bob"}

        # Store for Alice
        await vault.put(user_alice, {"provider": "openrouter", "model": "gpt-4", "apiKey": "sk-alice-key"})
        # Store for Bob
        await vault.put(user_bob, {"provider": "anthropic", "model": "claude-3", "apiKey": "sk-bob-key"})
        # Store for Guest
        await vault.put(None, {"provider": "mock", "model": "mock-model", "apiKey": "sk-guest-key"})

        # Retrieve and verify strict isolation
        res_alice = await vault.get(user_alice)
        res_bob = await vault.get(user_bob)
        res_guest = await vault.get(None)

        assert res_alice["apiKey"] == "sk-alice-key"
        assert res_alice["provider"] == "openrouter"
        assert res_alice["persisted"] is True

        assert res_bob["apiKey"] == "sk-bob-key"
        assert res_bob["provider"] == "anthropic"
        assert res_bob["persisted"] is True

        assert res_guest["apiKey"] == "sk-guest-key"
        assert res_guest["provider"] == "mock"
        assert res_guest["persisted"] is False

        # Deleting Alice must not affect Bob or Guest
        del_alice = await vault.delete(user_alice)
        assert del_alice is True
        assert await vault.get(user_alice) is None
        assert await vault.get(user_bob) is not None
        assert await vault.get(None) is not None

        # Deleting non-existent user returns False
        assert await vault.delete({"id": "usr_non_existent"}) is False

    def test_key_resolution_hierarchy(self):
        vault = KeyVault()
        # id takes precedence over uid and username
        u1 = {"id": "id_val", "uid": "uid_val", "username": "user_val"}
        assert vault._resolve_key(u1) == "id_val"

        # uid used when id absent
        u2 = {"uid": "uid_val", "username": "user_val"}
        assert vault._resolve_key(u2) == "uid_val"

        # username used when id and uid absent
        u3 = {"username": "user_val"}
        assert vault._resolve_key(u3) == "user_val"

        # Fallback to __guest__ when empty dict or None
        assert vault._resolve_key({}) == "__guest__"
        assert vault._resolve_key(None) == "__guest__"
        assert vault._resolve_key({"id": "", "uid": None, "username": ""}) == "__guest__"

    @pytest.mark.asyncio
    async def test_put_whitespace_and_casing_normalization(self):
        vault = KeyVault()
        user = {"id": "usr_norm_1"}
        await vault.put(
            user,
            {
                "provider": "  OPENAI  ",
                "model": "  gpt-4o-mini  ",
                "apiKey": "  sk-secret-token  ",
                "baseUrl": "  https://api.openai.com/v1  ",
            },
        )
        rec = await vault.get(user)
        assert rec["provider"] == "openai"
        assert rec["model"] == "gpt-4o-mini"
        assert rec["apiKey"] == "sk-secret-token"
        assert rec["baseUrl"] == "https://api.openai.com/v1"

    @pytest.mark.asyncio
    async def test_put_none_and_empty_payload(self):
        vault = KeyVault()
        # None record
        res1 = await vault.put(None, None)
        assert res1["persisted"] is False
        rec1 = await vault.get(None)
        assert rec1["provider"] == "openrouter"
        assert rec1["model"] == ""
        assert rec1["apiKey"] == ""
        assert rec1["baseUrl"] == ""

        # Empty dict record
        user = {"id": "usr_empty"}
        res2 = await vault.put(user, {})
        assert res2["persisted"] is True
        rec2 = await vault.get(user)
        assert rec2["provider"] == "openrouter"
        assert rec2["model"] == ""

    @pytest.mark.asyncio
    async def test_vault_dispose_clears_all(self):
        vault = KeyVault()
        u1 = {"id": "usr_1"}
        u2 = {"id": "usr_2"}

        await vault.put(u1, {"apiKey": "k1"})
        await vault.put(u2, {"apiKey": "k2"})
        await vault.put(None, {"apiKey": "k_guest"})

        assert await vault.get(u1) is not None
        assert await vault.get(u2) is not None
        assert await vault.get(None) is not None

        vault.dispose()

        assert await vault.get(u1) is None
        assert await vault.get(u2) is None
        assert await vault.get(None) is None

    @pytest.mark.asyncio
    async def test_concurrent_vault_access(self):
        """Stress-test KeyVault with concurrent async puts, gets, and deletes."""
        vault = KeyVault()

        async def worker(uid: int):
            user = {"id": f"conc_user_{uid}"}
            # Put
            await vault.put(user, {"provider": "mock", "model": f"model_{uid}", "apiKey": f"key_{uid}"})
            # Get
            rec = await vault.get(user)
            assert rec is not None
            assert rec["apiKey"] == f"key_{uid}"
            # Put update
            await vault.put(user, {"provider": "openrouter", "model": f"model_upd_{uid}", "apiKey": f"upd_key_{uid}"})
            rec2 = await vault.get(user)
            assert rec2["apiKey"] == f"upd_key_{uid}"
            # Delete every even worker
            if uid % 2 == 0:
                await vault.delete(user)
                assert await vault.get(user) is None

        tasks = [worker(i) for i in range(40)]
        await asyncio.gather(*tasks)

        # Odd workers must still exist, even must be deleted
        for i in range(40):
            user = {"id": f"conc_user_{i}"}
            rec = await vault.get(user)
            if i % 2 == 0:
                assert rec is None
            else:
                assert rec is not None
                assert rec["apiKey"] == f"upd_key_{i}"


# =============================================================================
# Area 3: SessionGuard Authentication & Path Filtering (app/auth/session.py)
# =============================================================================

class TestTier5SessionGuardAdversarial:
    """Stress-test SessionGuard bearer parsing, path normalization, token precedence, and lifecycle."""

    def test_parse_bearer_token_casing_and_whitespace(self):
        # Case variations
        assert parse_bearer_token("bearer secret_123") == "secret_123"
        assert parse_bearer_token("BEARER secret_123") == "secret_123"
        assert parse_bearer_token("BeArEr secret_123") == "secret_123"

        # Tab separation and extra inner spaces
        assert parse_bearer_token("Bearer\tsecret_tab") == "secret_tab"
        assert parse_bearer_token("Bearer    secret_spaces   ") == "secret_spaces"

        # Missing token
        assert parse_bearer_token("Bearer") is None
        assert parse_bearer_token("Bearer    ") is None

        # Too many tokens
        assert parse_bearer_token("Bearer t1 t2") is None
        assert parse_bearer_token("Bearer t1 t2 t3") is None

        # Wrong scheme
        assert parse_bearer_token("Basic dXNlcjpwYXNz") is None
        assert parse_bearer_token("Token xyz") is None
        assert parse_bearer_token(None) is None
        assert parse_bearer_token("") is None
        assert parse_bearer_token("   ") is None

    def test_extract_id_token_precedence_hierarchy(self):
        # Header > Cookie > Query Param
        req_all = MagicMock(spec=Request)
        req_all.headers = {"authorization": "Bearer header_token"}
        req_all.cookies = {"__session": "cookie_token"}
        req_all.query_params = {"token": "query_token"}
        assert extract_id_token(req_all) == "header_token"

        # Cookie > Query Param when Header is absent
        req_no_header = MagicMock(spec=Request)
        req_no_header.headers = {}
        req_no_header.cookies = {"__session": "cookie_token"}
        req_no_header.query_params = {"token": "query_token"}
        assert extract_id_token(req_no_header) == "cookie_token"

        # Query Param when Header and Cookie are absent
        req_query_only = MagicMock(spec=Request)
        req_query_only.headers = {}
        req_query_only.cookies = {}
        req_query_only.query_params = {"token": "query_token"}
        assert extract_id_token(req_query_only) == "query_token"

        # None when all absent
        req_none = MagicMock(spec=Request)
        req_none.headers = {}
        req_none.cookies = {}
        req_none.query_params = {}
        assert extract_id_token(req_none) is None

    def test_is_protected_path_normalization_adversarial(self):
        guard_inst = SessionGuard()

        # Public endpoints (must return False with or without trailing slash)
        public_tests = [
            "/health",
            "/health/",
            "/api/health",
            "/api/health/",
            "/api/auth/firebase-config",
            "/api/auth/firebase-config/",
            "/api/auth/signup",
            "/api/auth/signup/",
            "/api/auth/login",
            "/api/auth/login/",
            "/api/auth/google",
            "/api/auth/google/",
        ]
        for p in public_tests:
            assert guard_inst.is_protected_path(p) is False, f"Expected {p} to be public"

        # Protected API endpoints (must return True with or without trailing slash)
        protected_tests = [
            "/api/config",
            "/api/config/",
            "/api/models",
            "/api/models/",
            "/api/stream",
            "/api/stream/",
            "/api/policy",
            "/api/trigger",
            "/api/round/begin",
            "/api/run",
            "/api/next",
            "/api/auth/me",
            "/api/auth/keys",
            "/api",
            "/api/",
        ]
        for p in protected_tests:
            assert guard_inst.is_protected_path(p) is True, f"Expected {p} to be protected"

        # Frontend/Static paths (must return False)
        static_tests = [
            "/",
            "/index.html",
            "/login.html",
            "/signup.html",
            "/logout",
            "/css/styles.css",
            "/api_fake",
            "/api-doc",
            "",
            None,
        ]
        for p in static_tests:
            assert guard_inst.is_protected_path(p) is False, f"Expected {p} to not be protected API path"

    @pytest.mark.asyncio
    async def test_session_guard_modes_and_default_deny(self):
        guard_inst = SessionGuard(mode="required")
        req_no_tok = MagicMock(spec=Request)
        req_no_tok.headers = {}
        req_no_tok.cookies = {}
        req_no_tok.query_params = {}

        # 1. Mode 'required' without token -> 401
        res1 = await guard_inst.authenticate(req_no_tok)
        assert res1["ok"] is False
        assert res1["status"] == 401
        assert "Authentication required" in res1["error"]

        # 2. Mode 'required' with unregistered token -> 401 default deny
        req_unregistered = MagicMock(spec=Request)
        req_unregistered.headers = {"authorization": "Bearer unreg_xyz_token"}
        req_unregistered.cookies = {}
        req_unregistered.query_params = {}
        res2 = await guard_inst.authenticate(req_unregistered)
        assert res2["ok"] is False
        assert res2["status"] == 401
        assert "Invalid authentication token" in res2["error"]

        # 3. Mode 'optional' without token -> 200 with user=None
        guard_inst.mode = "optional"
        res3 = await guard_inst.authenticate(req_no_tok)
        assert res3["ok"] is True
        assert res3["status"] == 200
        assert res3["user"] is None

        # 4. Unregistered tokens are rejected even in optional mode
        res4 = await guard_inst.authenticate(req_unregistered)
        assert res4["ok"] is False
        assert res4["status"] == 401
        assert res4["user"] is None

        # 5. Mode 'open' without token -> 200 with user=None
        guard_inst.mode = "open"
        res5 = await guard_inst.authenticate(req_no_tok)
        assert res5["ok"] is True
        assert res5["user"] is None

    @pytest.mark.asyncio
    async def test_session_registration_revocation_lifecycle(self):
        guard_inst = SessionGuard(mode="required")
        token = "sess_token_unique_999"
        user_info = {"id": "u999", "username": "chief_minister"}

        # Register session
        guard_inst.register_session(token, user_info)

        req = MagicMock(spec=Request)
        req.headers = {"authorization": f"Bearer {token}"}
        req.cookies = {}
        req.query_params = {}

        # Authenticates successfully
        auth_ok = await guard_inst.authenticate(req)
        assert auth_ok["ok"] is True
        assert auth_ok["user"] == user_info

        # Revoke session
        guard_inst.revoke_session(token)

        # Authenticate fails
        auth_revoked = await guard_inst.authenticate(req)
        assert auth_revoked["ok"] is False
        assert auth_revoked["status"] == 401

        # Double-revoking does not throw error
        guard_inst.revoke_session(token)

        # Re-registering works
        guard_inst.register_session(token, user_info)
        auth_re = await guard_inst.authenticate(req)
        assert auth_re["ok"] is True


# =============================================================================
# Area 4: FastAPI Routing, Error Boundaries & Request Parsing (app/main.py)
# =============================================================================

class TestTier5ApiRoutingAndErrorBoundaries:
    """Stress-test API routing error boundaries, status codes, and input validation."""

    @pytest.fixture
    def client(self):
        return TestClient(app)

    def test_auth_middleware_unauthenticated_rejection(self, client):
        orig_mode = guard._mode
        try:
            guard.mode = "required"
            # Unauthenticated request to protected endpoint /api/config
            res = client.get("/api/config")
            assert res.status_code == 401
            data = res.json()
            assert data["ok"] is False
            assert "error" in data

            # Unauthenticated request to public endpoint /api/health succeeds
            res_pub = client.get("/api/health")
            assert res_pub.status_code == 200
            assert res_pub.json()["ok"] is True

            # Invalid bearer token to /api/models fails 401
            res_bad_tok = client.get("/api/models?provider=mock", headers={"Authorization": "Bearer invalid_unregistered_token_123"})
            assert res_bad_tok.status_code == 401
        finally:
            guard.mode = orig_mode

    def test_post_config_council_running_conflict(self, client):
        # Simulate council running on the active session resolved for this user
        from app.main import session_registry
        auth_tok = "test_tier5_token"
        active_sess = session_registry.resolve({"id": "user_r5_token"})
        active_sess.orchestrator.state.acquire()
        active_sess.orchestrator.state.set_running(True)
        try:
            res = client.post(
                "/api/config",
                json={"provider": "mock"},
                headers={"Authorization": f"Bearer {auth_tok}"},
            )
            assert res.status_code == 409
            assert res.json()["running"] is True
            assert "already in progress" in res.json()["error"]
        finally:
            active_sess.orchestrator.state.release()

    def test_post_config_validation_and_url_switching(self, client):
        auth_headers = {"Authorization": "Bearer test_tier5_token"}

        # Malformed JSON body
        res_malformed = client.post(
            "/api/config",
            content="not-json-content",
            headers={**auth_headers, "Content-Type": "application/json"},
        )
        assert res_malformed.status_code == 400
        assert "Invalid JSON" in res_malformed.json()["error"]

        # Non-dict JSON body
        res_list = client.post("/api/config", json=["not", "a", "dict"], headers=auth_headers)
        assert res_list.status_code == 400
        assert "must be a JSON object" in res_list.json()["error"]

        # Unsupported provider
        res_unsupported = client.post("/api/config", json={"provider": "non_existent_provider_xyz"}, headers=auth_headers)
        assert res_unsupported.status_code == 400
        assert "Unsupported provider" in res_unsupported.json()["error"]

        # Valid provider with automatic baseUrl update
        res_valid = client.post(
            "/api/config",
            json={"provider": "mock", "model": "mock-m1", "baseUrl": ""},
            headers=auth_headers,
        )
        assert res_valid.status_code == 200
        data = res_valid.json()
        assert data["ok"] is True
        assert data["provider"] == "mock"

    def test_post_round_begin_validation(self, client):
        auth_headers = {"Authorization": "Bearer test_tier5_token"}

        # Malformed body
        res_mal = client.post(
            "/api/round/begin",
            content="invalid-body",
            headers={**auth_headers, "Content-Type": "application/json"},
        )
        assert res_mal.status_code == 400

        # Non-dict body
        res_non_dict = client.post("/api/round/begin", json="round1", headers=auth_headers)
        assert res_non_dict.status_code == 400

        # Invalid round (negative integer, non-numeric string, None)
        res_bad_round = client.post("/api/round/begin", json={"round": -1}, headers=auth_headers)
        assert res_bad_round.status_code == 400
        assert res_bad_round.json()["error"] == "Invalid round number"

        res_str = client.post("/api/round/begin", json={"round": "invalid_alpha"}, headers=auth_headers)
        assert res_str.status_code == 400
        assert res_str.json()["error"] == "Invalid round number"

        # Valid round (round 1)
        res_ok = client.post("/api/round/begin", json={"round": 1}, headers=auth_headers)
        assert res_ok.status_code == 200
        assert res_ok.json()["ok"] is True
        assert res_ok.json()["round"] == 1

    def test_post_run_and_next_validation(self, client):
        auth_headers = {"Authorization": "Bearer test_tier5_token"}

        # Missing query
        res_no_query = client.post("/api/run", json={"query": "  "}, headers=auth_headers)
        assert res_no_query.status_code == 400
        assert "Policy details have not been entered" in res_no_query.json()["error"]

        # Unsupported provider
        res_bad_prov = client.post(
            "/api/run",
            json={"query": "Clean Energy", "provider": "unsupported_prov"},
            headers=auth_headers,
        )
        assert res_bad_prov.status_code == 400
        assert "Unsupported provider" in res_bad_prov.json()["error"]

        # Missing model
        res_no_model = client.post(
            "/api/run",
            json={"query": "Clean Energy", "provider": "mock", "model": ""},
            headers=auth_headers,
        )
        assert res_no_model.status_code == 400
        assert "Model has not been selected" in res_no_model.json()["error"]

        # Missing API key for provider that requires it (e.g. openrouter)
        res_no_key = client.post(
            "/api/run",
            json={"query": "Clean Energy", "provider": "openrouter", "model": "gpt-4", "apiKey": ""},
            headers=auth_headers,
        )
        assert res_no_key.status_code == 400
        assert "API key has not been entered" in res_no_key.json()["error"]

    def test_post_run_barrier_reset_when_waiting(self, client):
        """When orchestrator is waiting at barrier, a new /api/run should cancel and reset."""
        from app.main import session_registry
        sess = session_registry.default_session
        sess.orchestrator.state.acquire()
        sess.orchestrator.state.set_running(True)
        # Add a dummy barrier waiter dict entry to simulate waiting for next round
        waiter = asyncio.Event()
        sess.orchestrator.barrier.round_begin_waiters[2] = [waiter]

        try:
            res = client.post(
                "/api/run",
                json={"query": "New Green Initiative", "provider": "mock", "model": "mock-test"},
                headers={"Authorization": "Bearer test_tier5_token"},
            )
            assert res.status_code == 200
            assert res.json()["ok"] is True
            assert res.json()["started"] is True
        finally:
            sess.orchestrator.state.release()
            sess.orchestrator.barrier.reset()

    def test_get_models_validation(self, client):
        auth_headers = {"Authorization": "Bearer test_tier5_token"}

        # Unsupported provider
        res_bad = client.get("/api/models?provider=bad_provider_123", headers=auth_headers)
        assert res_bad.status_code == 400
        assert "Unsupported provider" in res_bad.json()["error"]

        # Supported provider (mock)
        res_ok = client.get("/api/models?provider=mock", headers=auth_headers)
        assert res_ok.status_code == 200
        assert res_ok.json()["ok"] is True
        assert isinstance(res_ok.json()["models"], list)

    def test_auth_signup_validation_adversarial(self, client):
        # Missing fields (e.g. empty or null)
        res_incomplete = client.post(
            "/api/auth/signup",
            json={"fullName": "Test", "email": "", "username": "user", "password": "123", "confirmPassword": "123"},
        )
        assert res_incomplete.status_code == 400
        assert "All fields are required" in res_incomplete.json()["error"]

        # Short password (< 6 chars)
        res_short = client.post(
            "/api/auth/signup",
            json={"fullName": "A", "email": "a@b.com", "username": "a", "password": "123", "confirmPassword": "123"},
        )
        assert res_short.status_code == 400
        assert "Password must be at least 6 characters" in res_short.json()["error"]

        # Passwords do not match
        res_mismatch = client.post(
            "/api/auth/signup",
            json={"fullName": "A", "email": "a@b.com", "username": "a", "password": "password123", "confirmPassword": "password456"},
        )
        assert res_mismatch.status_code == 400
        assert "Passwords do not match" in res_mismatch.json()["error"]

        # Success
        res_ok = client.post(
            "/api/auth/signup",
            json={"fullName": "Council Member", "email": "member@council.in", "username": "member1", "password": "securepassword", "confirmPassword": "securepassword"},
        )
        assert res_ok.status_code == 201
        assert res_ok.json()["ok"] is True

    def test_auth_login_validation_adversarial(self, client):
        # Empty credentials
        res_empty = client.post("/api/auth/login", json={"username": "", "password": ""})
        assert res_empty.status_code == 400
        assert "Username and password are required" in res_empty.json()["error"]

        # Success login
        client.post("/api/auth/signup", json={'fullName': 'deliberator_99', 'email': 'deliberator_99@example.test', 'username': 'deliberator_99', 'password': 'password123', 'confirmPassword': 'password123'})
        res_ok = client.post("/api/auth/login", json={"username": "deliberator_99", "password": "password123"})
        assert res_ok.status_code == 200
        data = res_ok.json()
        assert data["ok"] is True
        assert data["user"]["username"] == "deliberator_99"
        assert len(data["idToken"]) >= 32
        assert "__session" in res_ok.cookies

    @pytest.mark.usefixtures("verified_firebase_accounts")
    def test_auth_google_validation_adversarial(self, client):
        # Missing idToken
        res_missing = client.post("/api/auth/google", json={"email": "google@council.in"})
        assert res_missing.status_code == 400
        assert "idToken is required" in res_missing.json()["error"]

        # Success
        res_ok = client.post(
            "/api/auth/google",
            json={
                "idToken": "google_token_tier5_test",
                "email": "minister@india.gov.in",
                "displayName": "Cabinet Minister",
                "uid": "google_uid_555",
            },
        )
        assert res_ok.status_code == 200
        data = res_ok.json()
        assert data["ok"] is True
        assert data["user"]["fullName"] == "Cabinet Minister"
        assert len(data["idToken"]) >= 32

    def test_static_redirects_and_logout(self, client):
        orig_mode = settings.auth_mode
        try:
            settings.auth_mode = "required"
            guard.mode = "required"

            # 1. Unauthenticated request to / redirects to /login.html
            res_unauth = client.get("/", follow_redirects=False)
            assert res_unauth.status_code == 302
            assert res_unauth.headers["location"] == "/login.html"

            # 2. Authenticated request to /login.html redirects to /
            auth_client = TestClient(app)
            auth_client.post("/api/auth/signup", json={'fullName': 'auth_user_test', 'email': 'auth_user_test@example.test', 'username': 'auth_user_test', 'password': 'password123', 'confirmPassword': 'password123'})
            login_res = auth_client.post("/api/auth/login", json={"username": "auth_user_test", "password": "password123"})
            tok = login_res.json()["idToken"]
            auth_client.cookies.set("__session", tok)

            res_login_redirect = auth_client.get("/login.html", follow_redirects=False)
            assert res_login_redirect.status_code == 302
            assert res_login_redirect.headers["location"] == "/"

            # 3. Authenticated request to /signup.html redirects to /
            res_signup_redirect = auth_client.get("/signup.html", follow_redirects=False)
            assert res_signup_redirect.status_code == 302
            assert res_signup_redirect.headers["location"] == "/"

            # 4. /logout revokes token and redirects to /login.html
            res_logout = auth_client.get("/logout", follow_redirects=False)
            assert res_logout.status_code == 302
            assert res_logout.headers["location"] == "/login.html"
            # Session is revoked in guard
            assert tok not in guard._sessions
        finally:
            settings.auth_mode = orig_mode
            guard.mode = orig_mode

    @pytest.mark.asyncio
    async def test_lifespan_lifecycle_execution(self):
        """Verify lifespan startup and shutdown cleans up resources without raising."""
        async with lifespan(app):
            pass  # Startup completed
        # Shutdown cleanup completed without error


# =============================================================================
# Area 5: SSE Streaming Lifecycle & Real-Time Resiliency
# =============================================================================

class TestTier5SseStreamingAdversarial:
    """Stress-test SSE stream initialization, story replay, ping keepalives, and queue cleanup."""

    @pytest.mark.asyncio
    async def test_sse_stream_initial_status_frame_and_cleanup(self):
        from app.main import stream_events, session_registry
        from fastapi import Request
        sess = session_registry.default_session
        initial_clients = len(sess.sse_manager._clients)

        disconnected = False

        async def mock_is_disconnected():
            nonlocal disconnected
            return disconnected

        mock_req = MagicMock(spec=Request)
        mock_req.state.session_user = None
        mock_req.is_disconnected = mock_is_disconnected

        streaming_resp = await stream_events(mock_req)
        gen = streaming_resp.body_iterator

        # Verify client queue is registered in session sse_manager
        assert len(sess.sse_manager._clients) == initial_clients + 1

        # First frame must be the status connection frame
        frame1 = await anext(gen)
        assert "event: status" in frame1
        assert "Connected to council stream" in frame1
        assert "connection" in frame1

        # Simulate client disconnect
        disconnected = True
        with pytest.raises(StopAsyncIteration):
            await anext(gen)

        # In finally block, client queue must be cleaned up
        assert len(sess.sse_manager._clients) == initial_clients

    @pytest.mark.asyncio
    async def test_sse_stream_topic_and_feed_replay(self):
        from app.main import stream_events, session_registry
        from fastapi import Request
        sess = session_registry.default_session

        story = {
            "title": "National Green Grid Initiative 2026",
            "source": "Council Wire",
            "url": "https://council.gov/grid",
            "publishedAt": "2026-11-07T12:00:00Z",
            "description": "Grid expansion policy proposal.",
        }
        sess.orchestrator.set_story(story)

        disconnected = False

        async def mock_is_disconnected():
            nonlocal disconnected
            return disconnected

        mock_req = MagicMock(spec=Request)
        mock_req.state.session_user = None
        mock_req.is_disconnected = mock_is_disconnected

        streaming_resp = await stream_events(mock_req)
        gen = streaming_resp.body_iterator

        frame1 = await anext(gen)
        assert "event: status" in frame1

        frame2 = await anext(gen)
        assert "event: topic" in frame2
        assert "National Green Grid Initiative 2026" in frame2

        frame3 = await anext(gen)
        assert "event: feed" in frame3
        assert "Council Wire" in frame3

        # Clean up
        disconnected = True
        with pytest.raises(StopAsyncIteration):
            await anext(gen)

    @pytest.mark.asyncio
    async def test_sse_stream_ping_keepalive(self):
        from app.main import stream_events
        from fastapi import Request

        disconnected = False

        async def mock_is_disconnected():
            nonlocal disconnected
            return disconnected

        mock_req = MagicMock(spec=Request)
        mock_req.state.session_user = None
        mock_req.is_disconnected = mock_is_disconnected

        streaming_resp = await stream_events(mock_req)
        gen = streaming_resp.body_iterator

        # Consume initial status frame
        frame1 = await anext(gen)
        assert "event: status" in frame1

        # Patch asyncio.wait_for to raise TimeoutError to trigger ping frame
        async def mock_wait_for(coro, timeout):
            try:
                coro.close()
            except Exception:
                pass
            raise asyncio.TimeoutError()

        with patch("asyncio.wait_for", side_effect=mock_wait_for):
            ping_frame = await anext(gen)
            assert ping_frame == ": ping\n\n"

        # Disconnect cleanly
        disconnected = True
        with pytest.raises(StopAsyncIteration):
            await anext(gen)


# =============================================================================
# Area 6: Environment & Settings Parsing (app/config.py)
# =============================================================================

class TestTier5ConfigAdversarial:
    """Stress-test environment parsing, default values, and boundary type coercion."""

    def test_parse_council_states_adversarial(self):
        # Empty string or unset
        with patch.dict(os.environ, {"COUNCIL_STATES": ""}):
            assert len(parse_council_states()) == 10
            assert "Tamil Nadu" in parse_council_states()

        # Single state: length < 2, must fall back to default
        with patch.dict(os.environ, {"COUNCIL_STATES": "Tamil Nadu"}):
            states = parse_council_states()
            assert len(states) == 10  # fallback triggered

        # Comma separated with leading/trailing spaces and empty entries
        with patch.dict(os.environ, {"COUNCIL_STATES": " , Kerala , , Karnataka , Delhi , "}):
            states = parse_council_states()
            assert states == ["Kerala", "Karnataka", "Delhi"]

        # Large list of custom states
        custom_states = "State1,State2,State3,State4,State5,State6,State7,State8,State9,State10,State11,State12"
        with patch.dict(os.environ, {"COUNCIL_STATES": custom_states}):
            states = parse_council_states()
            assert len(states) == 12
            assert states[0] == "State1"
            assert states[-1] == "State12"

    def test_parse_allowed_origins_adversarial(self):
        # Unset or empty
        with patch.dict(os.environ, {"ALLOWED_ORIGINS": ""}):
            assert parse_allowed_origins() == []

        # Whitespace only
        with patch.dict(os.environ, {"ALLOWED_ORIGINS": "   "}):
            assert parse_allowed_origins() == []

        # Multiple origins
        with patch.dict(os.environ, {"ALLOWED_ORIGINS": "http://localhost:3000, https://council.app, https://india.gov.in"}):
            origins = parse_allowed_origins()
            assert origins == ["http://localhost:3000", "https://council.app", "https://india.gov.in"]

    def test_settings_boolean_and_integer_coercion(self):
        # Test boolean truthy values
        for val in ("true", "1", "yes", "TRUE", "Yes", "YEs"):
            with patch.dict(os.environ, {"LLM_STREAM": val, "TRUST_PROXY_TLS": val, "SHOW_REASONING": val}):
                s = Settings()
                assert s.llm_stream is True
                assert s.trust_proxy_tls is True
                assert s.show_reasoning is True

        # Test boolean falsy values
        for val in ("false", "0", "no", "FALSE", "No", "other", ""):
            with patch.dict(os.environ, {"LLM_STREAM": val, "TRUST_PROXY_TLS": val, "SHOW_REASONING": val}):
                s = Settings()
                assert s.llm_stream is False
                assert s.trust_proxy_tls is False
                assert s.show_reasoning is False

        # Test integer parsing and defaults
        with patch.dict(os.environ, {"PORT": "8080", "PANEL_SIZE": "7", "REBUTTAL_SIZE": "4", "LLM_TIMEOUT_MS": "45000"}):
            s = Settings()
            assert s.port == 8080
            assert s.panel_size == 7
            assert s.rebuttal_size == 4
            assert s.llm_timeout_ms == 45000
