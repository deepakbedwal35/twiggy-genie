"""Exercise a multi-turn checkout over the live chat endpoint."""

from evaluate import client, api, turn

client.headers["Authorization"] = (
    "Bearer " + api("eval/token", city="Bengaluru", diet="veg", budget=5000)["token"]
)


def edit(t):
    msg, events = turn(t)
    print(msg)
    return next(e["preview"] for e in events if "preview" in e)


a = edit("masala dosa")
b = edit("make it two")
assert b["total"] == 2 * a["total"]
d = edit("swap the dosa for something less spicy")
assert d["items"][0]["spice_level"] < b["items"][0]["spice_level"]
k = edit("make it 7")["confirmation_id"]
msg, events = turn("yes", k)
assert "again" in msg
k = next(e["preview"]["confirmation_id"] for e in events if "preview" in e)
assert client.get("/api/orders").json() == []
assert "placed" in turn("yes", k)[0]
assert "Placed" in turn("track")[0]
assert "Cancelled" in turn("cancel order")[0]
print("Edits, second approval, tracking and cancellation passed.")
a = edit("dosa")
turn("no", a["confirmation_id"])
turn("yes", a["confirmation_id"])
assert len(client.get("/api/orders").json()) == 1
b = edit("make it two")
for k in ("", "wrong", a["confirmation_id"]):
    turn("yes", k)
    assert len(client.get("/api/orders").json()) == 1
turn("clear")
for t in ("dosa allergic to sesame", "dosa allergic to coconut", "vegan dosa"):
    turn(t)
    assert not api("tools/view_cart")["items"]
print("Refusal, absent, wrong and stale approvals and unsupported restrictions passed.")
