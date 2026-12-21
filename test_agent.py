import asyncio
import httpx
import pytest
import agent


@pytest.mark.parametrize("status,count", [(401, 3), (503, 3), (400, 1), (429, 1)])
def test_failover(monkeypatch, status, count):
    calls = []
    for i, suffix in enumerate(("", "1", "2")):
        monkeypatch.setenv("GROQ_API_KEY" + suffix, str(i))

    async def post(self, url, headers, json):
        calls.append(headers["Authorization"])
        data = {
            "usage": {"total_tokens": 4},
            "choices": [
                {
                    "message": {
                        "tool_calls": [{"function": {"arguments": '{"dish":"dosa"}'}}]
                    }
                }
            ],
        }
        return httpx.Response(
            status if len(calls) < 3 else 200,
            json=data,
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    events = []
    result = asyncio.run(agent.groq("crispy crepe", events.append))
    assert calls == ["Bearer " + str(i) for i in range(count)]
    assert result.dish == "dosa" if count == 3 else result is None
    assert "Bearer" not in str(events)
