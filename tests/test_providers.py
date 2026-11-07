import pytest
from unittest.mock import AsyncMock, patch
from app.providers import create_driver, PROVIDER_REGISTRY
from app.providers.anthropic_driver import AnthropicDriver, normalize_anthropic_base_url
from app.providers.openai_driver import OpenAiDriver, normalize_base_url
from app.providers.mock_driver import MockDriver


def test_create_driver_all_providers():
    for name in PROVIDER_REGISTRY:
        driver = create_driver(name)
        assert driver is not None
        assert driver.provider == name


def test_anthropic_driver_base_url_normalization():
    assert normalize_anthropic_base_url("https://api.anthropic.com/v1/") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://api.anthropic.com/v1") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://custom.anthropic.com/") == "https://custom.anthropic.com"
    driver = AnthropicDriver(base_url="https://api.anthropic.com/v1/")
    assert driver.base_url == "https://api.anthropic.com"


@pytest.mark.asyncio
async def test_anthropic_driver_content_concatenation_and_thinking():
    driver = AnthropicDriver()
    fake_response_data = {
        "content": [
            {"type": "thinking", "thinking": "Internal model deliberation"},
            {"type": "text", "text": "Deliberation point 1. "},
            {"type": "text", "text": "Deliberation point 2."}
        ]
    }

    class MockResp:
        def raise_for_status(self):
            pass

        def json(self):
            return fake_response_data

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as m_post:
        m_post.return_value = MockResp()
        res = await driver.complete([{"role": "user", "content": "Analyze"}], baseUrl="https://proxy.test/v1")
        assert res == "Deliberation point 1. Deliberation point 2."
        # Verify endpoint does not have duplicate /v1/v1
        assert m_post.call_args[0][0] == "https://proxy.test/v1/messages"


def test_mock_driver_instantiation_with_provider_kwarg():
    driver1 = MockDriver()
    assert driver1.provider == "mock"
    driver2 = MockDriver(provider="mock")
    assert driver2.provider == "mock"
    driver3 = create_driver("mock")
    assert driver3.provider == "mock"


def test_anthropic_base_url_whitespace_and_stripping():
    # Robust whitespace and /v1 stripping
    assert normalize_anthropic_base_url("https://api.anthropic.com/v1/ ") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url(" https://api.anthropic.com/v1 ") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("   ") == "https://api.anthropic.com"
    assert normalize_anthropic_base_url(None) == "https://api.anthropic.com"
    assert normalize_anthropic_base_url("https://proxy.test/api/v1///") == "https://proxy.test/api"


def test_anthropic_driver_api_key_consistency():
    # Constructor accepts both apiKey and api_key
    d1 = AnthropicDriver(apiKey="sk-ant-camel")
    assert d1.api_key == "sk-ant-camel"
    assert d1._build_headers()["x-api-key"] == "sk-ant-camel"

    d2 = AnthropicDriver(api_key="sk-ant-snake")
    assert d2.api_key == "sk-ant-snake"
    assert d2._build_headers()["x-api-key"] == "sk-ant-snake"

    # create_driver with apiKey
    d3 = create_driver("anthropic", apiKey="sk-ant-factory")
    assert d3.api_key == "sk-ant-factory"
    assert d3._build_headers()["x-api-key"] == "sk-ant-factory"


@pytest.mark.asyncio
async def test_anthropic_driver_complete_api_key_override():
    driver = AnthropicDriver(api_key="sk-ant-default")

    class MockResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"content": [{"type": "text", "text": "OK"}]}

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as m_post:
        m_post.return_value = MockResp()

        # Override with apiKey
        await driver.complete([{"role": "user", "content": "hi"}], apiKey="sk-override-camel")
        headers_camel = m_post.call_args[1]["headers"]
        assert headers_camel["x-api-key"] == "sk-override-camel"

        # Override with api_key
        await driver.complete([{"role": "user", "content": "hi"}], api_key="sk-override-snake")
        headers_snake = m_post.call_args[1]["headers"]
        assert headers_snake["x-api-key"] == "sk-override-snake"


def test_openai_driver_api_key_and_base_url_consistency():
    d1 = OpenAiDriver(apiKey="sk-openai-camel")
    assert d1.api_key == "sk-openai-camel"
    assert d1._build_headers()["Authorization"] == "Bearer sk-openai-camel"

    d2 = OpenAiDriver(api_key="sk-openai-snake")
    assert d2.api_key == "sk-openai-snake"
    assert d2._build_headers()["Authorization"] == "Bearer sk-openai-snake"

    # Base URL whitespace normalization
    assert normalize_base_url("https://api.openai.com/v1/ ") == "https://api.openai.com"
    assert normalize_base_url(" https://api.openai.com/v1 ") == "https://api.openai.com"
