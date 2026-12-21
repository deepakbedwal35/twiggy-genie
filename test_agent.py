import asyncio
import httpx
import pytest
import intents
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
    result = asyncio.run(intents.groq("crispy crepe", events.append))
    assert calls == ["Bearer " + str(i) for i in range(count)]
    assert result.dish == "dosa" if count == 3 else result is None
    assert "Bearer" not in str(events)


@pytest.mark.parametrize(
    "phrase",
    [
        "less than rs 300",
        "upto 300",
        "300 se kam",
        "₹300 tak",
        "at most INR 300",
        "budget is 300",
    ],
)
def test_budgets(phrase):
    assert intents.parse("dosa " + phrase).max_total == 300


@pytest.mark.parametrize(
    "phrase,n",
    [
        ("ten paneer biryanis", 10),
        ("order 10 paneer biryanis", 10),
        ("dosa for three", 3),
        ("do dosa", 2),
        ("under 200 in 2 minutes", 1),
    ],
)
def test_quantities(phrase, n):
    assert intents.parse(phrase).quantity == n


def test_multiple_allergens():
    i = intents.parse("dosa, allergic to peanuts and dairy, tree nuts and soy")
    assert set(i.avoid) == {"peanut", "dairy", "tree_nut", "soy"}


def test_memory():
    def order(i):
        return dict(items=[dict(id=i, quantity=1)])

    state = dict(
        profile=agent.c.Profile(city="Bengaluru", diet="veg").model_dump(),
        orders={
            "a": order("D0001"),
            "b": order("D0001"),
            "c": dict(**order("D0002"), cancelled=True),
        },
    )
    assert agent.favourite(state)["id"] == "D0001"
