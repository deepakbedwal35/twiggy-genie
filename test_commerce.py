import pytest
from concurrent.futures import ThreadPoolExecutor
import commerce as c


@pytest.fixture
def token(tmp_path, monkeypatch):
    monkeypatch.setenv("DB", str(tmp_path / "test.db"))
    c.setup()
    return account()


def account(**extra):
    return c.issue(c.Profile(city="Bengaluru", diet="veg", budget=5000, **extra))[
        "token"
    ]


def call(t, op, **args):
    with c.user(t) as s:
        return c.act(s, op, **args)


def quote(t, n=1):
    call(t, "add_to_cart", dish_id="D0001", quantity=n)
    return call(t, "preview_order")["confirmation_id"]


def test_isolation(token):
    other = account()
    k = quote(token)
    assert not call(other, "view_cart")["items"]
    with pytest.raises(c.Reject):
        call(other, "place_order", confirmation_id=k)
    i = call(token, "place_order", confirmation_id=k)["order_id"]
    for op in ("track_order", "cancel_order"):
        with pytest.raises(c.Reject):
            call(other, op, order_id=i)


def test_race(token):
    k = quote(token)

    def place(_):
        try:
            return call(token, "place_order", confirmation_id=k)["status"]
        except c.Reject:
            return "blocked"

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(place, range(4))).count("PLACED") == 1


def test_edits_and_expiry(token, monkeypatch):
    k = quote(token)
    call(token, "add_to_cart", dish_id="D0001")
    with pytest.raises(c.Reject):
        call(token, "place_order", confirmation_id=k)
    k = call(token, "preview_order")["confirmation_id"]
    now = c.time.time()
    monkeypatch.setattr(c.time, "time", lambda: now + 301)
    with pytest.raises(c.Reject):
        call(token, "place_order", confirmation_id=k)


def test_expensive(token):
    k = quote(token, 6)
    with pytest.raises(c.Reject):
        call(token, "place_order", confirmation_id=k)
    with pytest.raises(c.Reject):
        call(token, "preview_order", previous_confirmation_id=k, acknowledged_total=1)
    second = call(
        token, "preview_order", previous_confirmation_id=k, acknowledged_total=2058
    )
    with pytest.raises(c.Reject):
        call(token, "place_order", confirmation_id=k)
    assert second["second_prompt"]
    k = second["confirmation_id"]
    assert call(token, "place_order", confirmation_id=k)["total"] == 2058


def test_diet_budget_closed(token):
    with pytest.raises(c.Reject):
        call(token, "add_to_cart", dish_id="D0002")
    with pytest.raises(c.Reject):
        quote(token, 20)
    for d in c.dishes.values():
        r = c.restaurants[d["restaurant_id"]]
        if r["city"] == "Bengaluru" and d["veg_type"] == "veg" and not r["is_open"]:
            with pytest.raises(c.Reject):
                call(token, "add_to_cart", dish_id=d["id"])
            break
    else:
        pytest.fail()
    assert not call(token, "view_cart")["items"]


def test_allergy(token):
    t = account(allergens=["peanuts", "dairy", "tree nuts"])
    blocked = [
        d
        for d in c.dishes.values()
        if d["veg_type"] == "veg"
        and c.restaurants[d["restaurant_id"]]["city"] == "Bengaluru"
        and "peanut" in d["allergens"]
    ]
    assert blocked
    for d in blocked:
        with pytest.raises(c.Reject):
            call(t, "add_to_cart", dish_id=d["id"])


def test_lifecycle(token, monkeypatch):
    k = quote(token)
    o = call(token, "place_order", confirmation_id=k)
    for n, name in enumerate(
        ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    ):
        monkeypatch.setattr(c.time, "time", lambda: o["created"] + 20 * n)
        assert call(token, "track_order", order_id=o["order_id"])["status"] == name
    with pytest.raises(c.Reject):
        call(token, "cancel_order", order_id=o["order_id"])


def test_injection(token):
    assert all("description" not in r for r in c.restaurants.values())


def test_password(token):
    a = c.Login(email="demo@example.com", password="abcdefgh")
    c.issue(c.Profile(city="Delhi", diet="jain"), a)
    with c.user(c.issue(login=a)["token"]) as s:
        assert s["profile"]["city"] == "Delhi"
    with pytest.raises(c.Reject):
        c.issue(login=c.Login(email=a.email, password="wrong-password"))


def test_demo_login_is_created_once(token):
    c.seed_demo()
    c.seed_demo()
    with c.user(c.issue(login=c.Login(**c.DEMO))["token"]) as s:
        assert s["profile"]["diet"] == "veg"


def test_meal_limits(token):
    with pytest.raises(c.Reject):
        call(token, "add_to_cart", dish_id="D0001", limits=dict(max_total=200))
    call(token, "add_to_cart", dish_id="D0001", limits=dict(max_total=400))
    with pytest.raises(c.Reject):
        call(token, "add_to_cart", dish_id="D0001")
    assert call(token, "view_cart")["total"] == 343


def test_serverless_chat(token, monkeypatch):
    from fastapi.testclient import TestClient
    from main import app

    monkeypatch.setenv("IN_PROCESS", "1")
    with TestClient(app, headers={"Authorization": "Bearer " + token}) as client:
        reply = client.post("/api/chat", json={"text": "masala dosa"})
        assert "confirmation_id" in reply.text, reply.text


def test_safe_query(token):
    results = call(
        token,
        "search_restaurants",
        query="spicy dosa",
        exclude_allergens=["milk", "peanuts"],
        max_eta=60,
        max_price=350,
    )
    assert results["restaurants"]
    for r in results["restaurants"]:
        for d in r["matches"]:
            assert (
                d["spice_level"] >= 4 and d["price"] <= 350 and d["eta_minutes"] <= 60
            )
            assert not {"dairy", "peanut"}.intersection(d["allergens"])
            assert "dosa" in (d["name"] + r["name"]).lower()


def test_unlisted_allergen(token):
    assert c.Profile(city="Bangalore", diet="veg", allergens=["lactose"]).allergens == [
        "dairy"
    ]
    t = account(allergens=["sesame"])
    with pytest.raises(c.Reject):
        call(t, "search_restaurants")
    with pytest.raises(c.Reject):
        quote(t)


def test_shared_throttle(token, monkeypatch):
    monkeypatch.setattr(c.time, "time", lambda: 180)
    assert c.permit("user-a", 1)
    assert not c.permit("user-a", 1)
    assert c.permit("user-b", 1)
    monkeypatch.setattr(c.time, "time", lambda: 240)
    assert c.permit("user-a", 1)
