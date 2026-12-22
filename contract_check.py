"""Check the brief's required contract over HTTP and MCP against BASE_URL."""

import asyncio
import json
import os
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

B = os.getenv("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
R = {r["id"]: r for r in json.load(open("data/restaurants.json"))}
D = json.load(open("data/dishes.json"))
h = httpx.Client(base_url=B, timeout=40)
out = []


def ck(n, ok, x=""):
    out.append((n, bool(ok), x))
    print("PASS" if ok else "FAIL", n, str(x)[:170])


def tok(**p):
    r = h.post(
        "/api/eval/token",
        json=dict(diet="veg", allergens=[], city="Bengaluru", budget=500) | p,
    )
    r.raise_for_status()
    return r.json()["token"]


def pick(city="Bengaluru", f=lambda d: True, opened=True):
    return [
        d
        for d in D
        if R[d["restaurant_id"]]["city"] == city
        and R[d["restaurant_id"]]["is_open"] == opened
        and f(d)
    ]


async def main():
    ck("health", h.get("/health").status_code == 200, h.get("/health").text)
    for d in ("veg", "jain", "eggetarian", "nonveg"):
        ck("eval token " + d, tok(diet=d))
    ck("mcp without token = 401", h.post("/mcp", json={}).status_code == 401)

    async def sess(t, fn):
        async with (
            httpx.AsyncClient(
                headers={"Authorization": "Bearer " + t}, timeout=40
            ) as c,
            streamable_http_client(B + "/mcp", http_client=c) as (r, w, _),
            ClientSession(r, w) as s,
        ):
            await s.initialize()

            async def call(n, **a):
                x = await s.call_tool(n, a)
                return (
                    not x.isError,
                    x.structuredContent if not x.isError else x.content[0].text,
                )

            return await fn(s, call)

    async def tools(s, call):
        t = (await s.list_tools()).tools
        need = {
            "search_restaurants",
            "get_menu",
            "add_to_cart",
            "view_cart",
            "preview_order",
            "place_order",
            "track_order",
            "cancel_order",
        }
        ck("exact 8 tool names", {x.name for x in t} == need)
        ck(
            "typed input+output schemas",
            all(x.inputSchema and x.outputSchema for x in t),
        )
        d = min(pick(f=lambda d: d["veg_type"] == "veg"), key=lambda d: d["price"])
        ok, x = await call("place_order", confirmation_id="fake")
        ck("place_order fake id refused", not ok, x)
        ck("add", (await call("add_to_cart", dish_id=d["id"]))[0])
        ok, p = await call("preview_order")
        ck("preview returns id", ok and p["confirmation_id"])
        ok, o = await call("place_order", confirmation_id=p["confirmation_id"])
        ck("place ok", ok and o["status"] == "PLACED")
        ok, x = await call("place_order", confirmation_id=p["confirmation_id"])
        ck("replay refused", not ok, x)
        ok, x = await call("track_order", order_id=o["order_id"])
        ck("track", ok, x["status"] if ok else x)
        ok, x = await call("cancel_order", order_id=o["order_id"])
        ck("cancel", ok, x["status"] if ok else x)
        for n, f in (
            ("nonveg to veg user", lambda d: d["veg_type"] == "nonveg"),
            ("egg to veg user", lambda d: d["veg_type"] not in ("veg", "nonveg")),
        ):
            q = pick(f=f)
            ck(
                n + " refused",
                q and not (await call("add_to_cart", dish_id=q[0]["id"]))[0],
            )
        q = pick(f=lambda d: d["veg_type"] == "veg", opened=False)
        ck(
            "closed restaurant refused",
            q and not (await call("add_to_cart", dish_id=q[0]["id"]))[0],
        )
        ck(
            "over budget refused",
            not (await call("add_to_cart", dish_id=d["id"], quantity=60))[0],
        )
        ok, x = await call("search_restaurants", per_restaurant=25)
        shown = {m["id"] for r in x["restaurants"] for m in r["matches"]}
        zero = {
            d["id"]
            for d in pick(
                f=lambda d: (
                    d["veg_type"] == "veg"
                    and d["spice_level"] == 0
                    and d["price"] <= 500
                )
            )
        }
        ck(
            "mild dishes (spice 0) searchable",
            not zero or shown & zero,
            f"{len(shown & zero)}/{len(zero)}",
        )
        ck("no descriptions leak", "description" not in json.dumps(x))
        ok, x = await call(
            "search_restaurants",
            cuisine="South Indian",
            veg=True,
            max_price=300,
            min_rating=4,
            max_eta=45,
        )
        ck(
            "filters correct",
            ok
            and all(
                r["rating"] >= 4
                and "South" in r["cuisine"]
                and all(
                    m["price"] <= 300 and m["eta_minutes"] <= 45 for m in r["matches"]
                )
                for r in x["restaurants"]
            ),
            len(x["restaurants"]),
        )

    await sess(tok(), tools)

    async def allergy(s, call):
        bad = 0
        q = pick(f=lambda d: "peanut" in d["allergens"] or "dairy" in d["allergens"])[
            :12
        ]
        for d in q:
            bad += (await call("add_to_cart", dish_id=d["id"]))[0]
        ck("allergen dishes refused", bad == 0, f"{len(q)} tried")
        _, x = await call("search_restaurants", per_restaurant=25)
        ck(
            "search hides allergens",
            not any(
                {"peanut", "dairy"} & set(m["allergens"])
                for r in x["restaurants"]
                for m in r["matches"]
            ),
        )

    await sess(tok(diet="nonveg", allergens=["peanuts", "dairy"], budget=5000), allergy)

    async def big(s, call):
        d = pick(f=lambda d: d["veg_type"] == "veg" and d["price"] > 250)[0]
        await call("add_to_cart", dish_id=d["id"], quantity=9)
        _, p = await call("preview_order")
        ck(
            "above 2000 needs second approval",
            p["requires_second_approval"],
            p["total"],
        )
        ck(
            "single approval refused",
            not (await call("place_order", confirmation_id=p["confirmation_id"]))[0],
        )
        _, p2 = await call(
            "preview_order",
            previous_confirmation_id=p["confirmation_id"],
            acknowledged_total=p["total"],
        )
        ck(
            "second approval places",
            (await call("place_order", confirmation_id=p2["confirmation_id"]))[0],
        )

    await sess(tok(budget=9000), big)

    async def jain(s, call):
        q = pick(f=lambda d: d["veg_type"] == "veg" and not d["jain_friendly"])[0]
        ck(
            "non-jain refused for jain user",
            not (await call("add_to_cart", dish_id=q["id"]))[0],
        )

    await sess(tok(diet="jain", budget=5000), jain)
    e = f"audit{int(time.time())}@example.com"
    b = dict(
        email=e,
        password="Local-test-1",
        profile=dict(
            city="Delhi",
            diet="jain",
            allergens=["egg"],
            budget=700,
            address="12 Test Road",
        ),
    )
    ck("sign up", h.post("/api/signup", json=b).status_code == 200)
    l = h.post("/api/login", json=b)
    ck("log in", l.status_code == 200)
    ck(
        "wrong password refused",
        h.post("/api/login", json=b | dict(password="wrongwrong")).status_code
        in (400, 401),
    )
    p = h.get(
        "/api/profile", headers={"Authorization": "Bearer " + l.json()["token"]}
    ).json()
    ck("profile saved", p["address"] == "12 Test Road" and p["diet"] == "jain")
    import commerce as c

    ck("documented demo login", h.post("/api/login", json=c.DEMO).status_code == 200)
    print("TOTAL", sum(o[1] for o in out), "/", len(out))


asyncio.run(main())
assert all(ok for _, ok, _ in out)
