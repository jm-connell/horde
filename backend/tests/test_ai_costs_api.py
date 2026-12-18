"""OpenRouter spend: the costs page and the hard weekly limit."""

from __future__ import annotations

import httpx
import pytest

from app.services import app_settings
from app.services.ai import cost_ledger, provider, worker

OR_URL = "https://openrouter.ai/api/v1"


def test_hard_weekly_limit_pauses_ai_and_refuses_further_openrouter_calls(
    client, member_client, serve_ai
):
    requests: list[httpx.Request] = []

    def openrouter(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "hello"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2, "cost": 0.02},
            },
        )

    serve_ai(openrouter)
    app_settings.save(
        {
            "ai": {
                "base_url": OR_URL,
                "api_key": "sk-or",
                "chat_model": "google/x",
                "weekly_budget_usd": 0.01,
                "budget_hard_limit": True,
            }
        }
    )
    llm = provider.OpenAICompatProvider(provider.Connection(OR_URL, "sk-or"))
    assert llm.chat("hi", "google/x", usage_kind="summary") == "hello"

    costs = client.get("/api/ai/costs").json()
    assert (costs["d7"], costs["d7_calls"], costs["all"]) == (0.02, 1, 0.02)
    assert costs["weekly_budget_usd"] == 0.01
    assert costs["hard_limit"] and costs["over_budget"] and costs["blocked"]
    assert client.get("/api/settings").json()["ai"]["paused"] is True
    assert worker._process_one() is False
    assert client.get("/api/ai/status").json()["blocked_reason"] == (
        "AI queue is paused"
    )

    sent = len(requests)
    with pytest.raises(cost_ledger.OpenRouterBudgetExceeded):
        llm.chat("again", "google/x", usage_kind="summary")
    assert len(requests) == sent  # refused before any request went out

    assert member_client.get("/api/ai/costs").status_code == 403
