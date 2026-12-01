from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_regression_bug01_base_url_resolution_and_run_alias():
    # 1. Switching provider without baseUrl adopts new provider's default
    res = client.post(
        "/api/config",
        json={"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": ""},
        headers={"Authorization": "Bearer test_token"},
    )
    assert res.status_code == 200
    assert res.json()["baseUrl"] == "http://localhost:1235/v1"

    # 2. Updating config without changing provider retains configured baseUrl
    res2 = client.post(
        "/api/config",
        json={"provider": "lmstudio", "model": "qwen2.5-14b-instruct", "apiKey": ""},
        headers={"Authorization": "Bearer test_token"},
    )
    assert res2.status_code == 200
    assert res2.json()["baseUrl"] == "http://localhost:1235/v1"

    # 3. Providing explicit custom baseUrl uses the custom baseUrl
    res3 = client.post(
        "/api/config",
        json={"provider": "lmstudio", "model": "qwen2.5-7b-instruct", "apiKey": "", "baseUrl": "http://192.168.1.100:1234/v1"},
        headers={"Authorization": "Bearer test_token"},
    )
    assert res3.status_code == 200
    assert res3.json()["baseUrl"] == "http://192.168.1.100:1234/v1"

    # 4. GET /api/models with provider param adopts target provider's default baseUrl
    res_models = client.get("/api/models?provider=groq", headers={"Authorization": "Bearer test_token"})
    assert res_models.status_code == 200
    assert res_models.json()["ok"] is True

    # 5. POST /api/run alias functions identically to /api/next
    res_run = client.post(
        "/api/run",
        json={"query": "National AI Initiative", "provider": "mock", "model": "mock-model", "apiKey": ""},
        headers={"Authorization": "Bearer test_token"},
    )
    assert res_run.status_code == 200
    assert res_run.json()["started"] is True


def test_regression_bug06_prompt_template_syntax():
    from app.prompts.council_prompts import build_impact_prompt
    agent = {"state": "Maharashtra", "party": "Shiv Sena", "focus": "Commerce"}
    story = {"title": "Ports Modernization Act", "description": "Investment in deepwater ports."}
    messages, limit = build_impact_prompt(agent, story)
    assert limit == 4096
    user_prompt = messages[1]["content"]
    assert not user_prompt.startswith("Policy: $")
    assert "Policy: Ports Modernization Act\nInvestment in deepwater ports." in user_prompt
    assert "${title}" not in user_prompt
    assert "${desc}" not in user_prompt


def test_regression_bug07_login_response_id_token():
    client.post("/api/auth/signup", json={'fullName': 'bob', 'email': 'bob@example.test', 'username': 'bob', 'password': 'password123', 'confirmPassword': 'password123'})
    res = client.post("/api/auth/login", json={"username": "bob", "password": "password123"})
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert len(data["idToken"]) >= 32
    assert data["user"]["username"] == "bob"
    assert "__session" in res.cookies


def test_regression_bug08_post_endpoints_malformed_and_non_dict_json():
    endpoints = [
        "/api/round/begin",
        "/api/config",
        "/api/auth/signup",
        "/api/auth/login",
        "/api/auth/google",
    ]
    headers = {"Authorization": "Bearer test_token", "Content-Type": "application/json"}
    for ep in endpoints:
        # Non-JSON content string
        r_malformed = client.post(ep, content="not-a-valid-json{{{", headers=headers)
        assert r_malformed.status_code == 400, f"Expected 400 on malformed JSON for {ep}, got {r_malformed.status_code}"
        assert r_malformed.json()["ok"] is False

        # Non-dict JSON payload (list)
        r_list = client.post(ep, json=[1, 2, 3], headers=headers)
        assert r_list.status_code == 400, f"Expected 400 on non-dict payload for {ep}, got {r_list.status_code}"
        assert r_list.json()["ok"] is False
