"""Conversations a real person would type, run through the actual chat endpoint."""

import json

import pytest
from fastapi.testclient import TestClient

import commerce as c
from intents import Intent, excludes_unknown, parse, tidy_extraction
from matching import SWEETS


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("DB", str(tmp_path_factory.mktemp("chat") / "chat.db"))
    patch.setenv("IN_PROCESS", "1")
    for name in ("DATABASE_URL", "GROQ_API_KEY", "GROQ_API_KEY1", "GROQ_API_KEY2"):
        patch.setenv(name, "")
    from main import app, server

    # The MCP session manager can only start once per process.
    server._session_manager = None
    server.streamable_http_app()
    app.router.routes[-1].app = server.streamable_http_app()
    with TestClient(app) as running:
        yield running
    patch.undo()


class Chat:
    def __init__(self, client, **profile):
        self.client, self.quote, self.preview = client, "", None
        profile = dict(city="Bengaluru", diet="veg", budget=900) | profile
        token = client.post("/api/eval/token", json=profile).json()["token"]
        self.headers = {"Authorization": "Bearer " + token}

    def say(self, text):
        body = dict(text=text, confirmation_id=self.quote)
        reply = self.client.post("/api/chat", json=body, headers=self.headers)
        message = ""
        for line in reply.text.splitlines():
            event = json.loads(line)
            message += event.get("delta", "")
            if event.get("preview"):
                self.preview = event["preview"]
                self.quote = self.preview["confirmation_id"]
        return message.strip()

    def orders(self):
        return self.client.get("/api/orders", headers=self.headers).json()


@pytest.mark.parametrize("text", ["yes, please", "Yeah!", "sure, go ahead", "haan ji"])
def test_clear_consent_orders_once(client, text):
    chat = Chat(client)
    chat.say("masala dosa")
    assert "Order placed" in chat.say(text)
    chat.say(text)
    assert len(chat.orders()) == 1


@pytest.mark.parametrize("text", ["ok", "hmm", "great", "yes but make it two"])
def test_unclear_replies_never_order(client, text):
    chat = Chat(client)
    chat.say("masala dosa")
    assert "Reply yes to confirm" in chat.say(text)
    assert not chat.orders()


def test_change_after_yes_updates_quantity(client):
    chat = Chat(client, budget=5000)
    chat.say("masala dosa")
    chat.say("yes but make it two")
    assert chat.preview["items"][0]["quantity"] == 2
    chat.say("make it six please")
    assert chat.preview["items"][0]["quantity"] == 6


def test_cancel_open_quote_keeps_earlier_order(client):
    chat = Chat(client)
    chat.say("masala dosa")
    chat.say("yes")
    chat.say("gulab jamun")
    assert chat.say("cancel").startswith("No order placed")
    assert [o["status"] for o in chat.orders()] == ["PLACED"]


def test_track_and_cancel_wording(client):
    chat = Chat(client)
    chat.say("masala dosa")
    chat.say("yes")
    assert chat.say("Where is my order?") == "Placed"
    assert chat.say("please cancel my order") == "Cancelled"


def test_yes_to_substitute_only_previews(client):
    chat = Chat(client, city="Delhi", diet="nonveg")
    assert "try it" in chat.say("chicken biryani")
    assert "Reply yes to confirm" in chat.say("yes")
    assert not chat.orders()


@pytest.mark.parametrize("dish", ["Mysore Masala Dosa", "Masala Dosa", "Gulab Jamun"])
def test_exact_dish_is_preferred(client, dish):
    chat = Chat(client)
    chat.say(dish.lower())
    assert chat.preview["items"][0]["name"].split(" (")[0] == dish


def test_every_open_venue_by_name():
    for r in c.restaurants.values():
        i = parse(f"order from {r['name']} under 500")
        assert (i.restaurant, i.dish, i.cuisine) == (r["name"].lower(), "", "")
        assert i.max_total == 500


@pytest.mark.parametrize(
    "text,expected",
    [
        ("dosa, not too spicy", dict(spicy=False, not_spicy=True)),
        ("teekha nahi chahiye, dosa", dict(spicy=False, not_spicy=True)),
        ("something spicy, no chicken", dict(dish="", spicy=True, vegetarian=True)),
        ("non veg biryani", dict(dish="biryani", vegetarian=False)),
        ("masala dosa for 300", dict(quantity=1, max_total=300)),
        ("I'd like 3 idli", dict(quantity=3)),
        ("under 300 dosa in 30 minutes", dict(quantity=1, max_total=300, minutes=30)),
        ("dosa under 1.5k", dict(max_total=1500)),
    ],
)
def test_wording(text, expected):
    result = parse(text).model_dump()
    assert {k: result[k] for k in expected} == expected


def test_unknown_exclusions_still_ask():
    assert excludes_unknown("pizza without mushrooms")
    assert excludes_unknown("no chicken, no mushrooms")
    assert not excludes_unknown("no chicken")
    assert not excludes_unknown("dosa without peanuts")


def test_used_confirmation_names_the_order(tmp_path, monkeypatch):
    monkeypatch.setenv("DB", str(tmp_path / "used.db"))
    monkeypatch.setenv("DATABASE_URL", "")
    c.setup()
    token = c.issue(c.Profile(city="Bengaluru", diet="veg", budget=900))["token"]

    def call(op, **args):
        with c.user(token) as state:
            return c.act(state, op, **args)

    call("add_to_cart", dish_id="D0001")
    quote = call("preview_order")["confirmation_id"]
    order = call("place_order", confirmation_id=quote)["order_id"]
    with pytest.raises(c.Reject, match=order):
        call("place_order", confirmation_id=quote)


def test_search_includes_dishes_with_no_spice(client):
    """Spice level 0 is valid. Searches must not hide those dishes."""
    chat = Chat(client, diet="nonveg", budget=3000)
    found = client.post(
        "/api/tools/search_restaurants",
        json=dict(per_restaurant=25),
        headers=chat.headers,
    ).json()["restaurants"]
    shown = {d["id"] for r in found for d in r["matches"]}
    plain = {
        d["id"]
        for d in c.dishes.values()
        if d["spice_level"] == 0
        and c.restaurants[d["restaurant_id"]]["city"] == "Bengaluru"
        and c.restaurants[d["restaurant_id"]]["is_open"]
    }
    assert plain and len(plain & shown) > 0
    r = next(r for r in c.restaurants.values() if r["name"] == "Dosa Junction 7")
    chat = Chat(client, city=r["city"], diet="nonveg", budget=3000)
    chat.say("rasmalai from Dosa Junction 7")
    assert chat.preview["items"][0]["restaurant_id"] == r["id"]


@pytest.mark.parametrize("diet", ["veg", "nonveg", "jain"])
def test_open_requests_and_swaps_choose_a_meal(client, diet):
    chat = Chat(client, diet=diet, budget=3000)
    chat.say("something not spicy for dinner")
    assert chat.preview["items"][0]["name"].split(" (")[0].lower() not in SWEETS
    chat.say("clear")
    chat.say("masala dosa")
    chat.say("swap the dosa for something less spicy")
    if diet != "jain":
        assert chat.preview["items"][0]["name"].split(" (")[0].lower() not in SWEETS


def test_dessert_is_still_available_when_asked(client):
    chat = Chat(client, budget=3000)
    chat.say("gulab jamun")
    assert "Gulab Jamun" in chat.preview["items"][0]["name"]


@pytest.mark.parametrize("text", ["something sweet", "kuch meetha khana hai", "mithai"])
def test_sweet_requests_search_desserts(text):
    assert parse(text).cuisine == "Desserts"


def test_model_course_word_becomes_a_cuisine():
    i = tidy_extraction(Intent(dish="dessert"))
    assert (i.dish, i.cuisine) == ("", "Desserts")
    assert tidy_extraction(Intent(dish="dosa")).dish == "dosa"
