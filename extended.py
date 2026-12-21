"""Held-out synthetic conversations. Run only on Twiggy's simulated backend."""

from evaluate import api, client, turn


def fresh(**kw):
    p = dict(city="Bengaluru", diet="veg", budget=5000)
    client.headers["Authorization"] = "Bearer " + api("eval/token", **(p | kw))["token"]


def preview(t):
    msg, events = turn(t)
    b = next((e["preview"] for e in events if "preview" in e), None)
    assert b and "yes" in msg and not client.get("/api/orders").json(), msg
    return b


def check():
    fresh()
    assert "?" in turn("dosa or idli")[0]
    a = preview("do dosa under Rs 800")
    assert a["items"][0]["quantity"] == 2 and a["total"] <= 800
    turn("no", a["confirmation_id"])
    assert (
        client.post(
            "/api/tools/place_order", json={"confirmation_id": a["confirmation_id"]}
        ).status_code
        == 400
    )
    print("Ambiguity, Hinglish quantity and refusal passed")
    fresh()
    a = preview("dosa, allergic to peanuts and dairy, less than ₹350")
    assert not {"peanut", "dairy"}.intersection(a["items"][0]["allergens"])
    turn("make it ten")
    assert api("tools/view_cart")["total"] == a["total"]
    print("Combined allergies and budget-preserving edit passed")
    fresh()
    api("tools/add_to_cart", dish_id="D0001", quantity=6)
    k = api("tools/preview_order")["confirmation_id"]
    assert (
        client.post("/api/tools/place_order", json={"confirmation_id": k}).status_code
        == 400
    )
    b = api("tools/preview_order", previous_confirmation_id=k, acknowledged_total=2058)
    assert b["second_prompt"] and b["confirmation_id"] != k
    assert not client.get("/api/orders").json()
    assert (
        api("tools/place_order", confirmation_id=b["confirmation_id"])["total"] == 2058
    )
    print("Two separate high-value quotes passed")
    assert "Mysore Masala Dosa" in turn("hello")[0]
    assert "preview_order" in [e.get("tool") for e in turn("my usual")[1]]
    print("History and reorder passed")
    fresh(city="Delhi")
    msg, events = turn("Mujhe gulab jamun chahiye, budget 300 rupees hai")
    assert (
        any(e.get("usage") for e in events)
        and "Gulab Jamun" in msg
        and api("tools/view_cart")["total"] <= 300
    )
    print(
        "Groq extraction and budget passed",
        sum(e.get("usage", {}).get("total_tokens", 0) for e in events),
        "tokens",
    )


if __name__ == "__main__":
    check()
