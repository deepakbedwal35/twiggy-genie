import asyncio
import json
import os
import re
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field

import commerce as c
from intents import NUMBER, NUMBERS, excludes_unknown, groq, parse
from matching import select_meal


class Turn(BaseModel):
    text: str = Field(min_length=1, max_length=800)
    confirmation_id: str = ""


def summary(b):
    return (
        ", ".join(f"{d['quantity']} × {d['name']}" for d in b["items"])
        + f" · ₹{b['total']} · {b['eta_minutes']} min · {b['address']}, {b['city']}"
    )


def favourite(state):
    from collections import Counter

    p = state["profile"]
    seen = {}
    count = Counter()
    for order in reversed(state["orders"].values()):
        if order.get("cancelled"):
            continue
        for item in order["items"]:
            d = c.dishes[item["id"]]
            r = c.restaurants[d["restaurant_id"]]
            if (
                r["city"] == p["city"]
                and r["is_open"]
                and c.allowed(d, p["diet"], p["allergens"])
                and d["price"] <= p["budget"]
            ):
                seen.setdefault(d["id"], item)
                count[d["id"]] += 1
    if count:
        return seen[count.most_common(1)[0][0]]


ACCEPT = {
    "yes", "yeah", "yep", "yup", "haan", "ha", "haan ji", "sure", "confirm",
    "yes please", "yes confirm", "confirm order", "go ahead", "yes go ahead",
    "sure go ahead", "place order", "place the order", "yes place order",
    "yes place the order",
}  # fmt: skip
# Friendly but not consent. These show the quote again instead of ordering.
UNSURE = {"ok", "okay", "k", "hmm", "fine", "alright", "cool", "done", "great", "nice"}
DECLINE = {"no", "nope", "stop", "nahi", "no thanks", "no thank you", "not now"}
THANKS = {"thanks", "thank you", "thank you so much", "thx"}
CANCEL = re.compile(
    r"(?:please |pls |can you |i want to )?cancel(?: it| that| this| (?:my |the )?(?:last )?order)?(?: please)?"
)
TRACK = re.compile(
    r"track\b.*|(?:where(?: is|'s|s)|status of|what is the status of) my (?:order|food)|(?:my )?order status|status"
)


def tidy(text):
    """Lowercase and drop punctuation that does not change the meaning."""
    t = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" .!?,")
    simple = re.sub(r"[,.!?]", "", t)
    if simple in ACCEPT | UNSURE | DECLINE | THANKS:
        return simple
    # "yes but make it two" is a change request, never consent.
    return re.sub(r"^(?:yes|yeah|ok|okay|sure|haan)[, ]+(?:but |and )?(?=\w)", "", t)


def begin_turn(token, text):
    """Consume pending suggestions once and invalidate an explicitly refused quote."""
    with c.user(token, read=text in ACCEPT) as state:
        if text in ACCEPT:
            return state, None, False
        state["stage"] = None
        # A bare "cancel" while a quote is open refuses that quote. It must not
        # cancel an earlier order.
        declined = text in DECLINE or (
            text in ("cancel", "cancel it", "cancel that") and bool(state["preview"])
        )
        if declined:
            state["preview"] = None
        return state, state.pop("alternative", None), declined


def save_dialogue(token, **updates):
    with c.user(token) as state:
        state.update(updates)


async def decide(token, turn, call, emit):
    t = tidy(turn.text)
    s, alternative, declined = await asyncio.to_thread(begin_turn, token, t)
    p = s["profile"]
    last = next(reversed(s["orders"]), None)
    v = s["preview"]
    stage = s.get("stage")
    prefs = s.get("prefs", {})

    async def preview():
        b = await call("preview_order")
        await asyncio.to_thread(save_dialogue, token, stage=[b["confirmation_id"], 1])
        emit(dict(preview=b))
        return summary(b) + ". Place this order? Reply yes to confirm."

    if t in ACCEPT and s.get("alternative") and not stage:
        # "yes" to a suggested substitute only adds it and shows a quote.
        alternative = s["alternative"]
        await asyncio.to_thread(save_dialogue, token, alternative=None)
        t = "try it"
    if t in ACCEPT:
        k = turn.confirmation_id
        if not k or not v or v["confirmation_id"] != k or not stage or stage[0] != k:
            return "Please preview your cart first."
        if v["requires_second_approval"]:
            quote = await call("view_cart")
            second = await call(
                "preview_order",
                previous_confirmation_id=k,
                acknowledged_total=quote["total"],
            )
            await asyncio.to_thread(
                save_dialogue, token, stage=[second["confirmation_id"], 2]
            )
            emit(dict(preview=second))
            return summary(second) + ". Above ₹2,000. Reply yes again to confirm."
        o = await call("place_order", confirmation_id=k)
        emit(dict(order=o))
        return "Order placed. " + summary(o)
    if alternative and (t == "try it" or t in UNSURE):
        await call(
            "add_to_cart",
            dish_id=alternative[0],
            quantity=alternative[1],
            limits=alternative[2],
        )
        await asyncio.to_thread(save_dialogue, token, prefs=alternative[2])
        return await preview()
    if declined:
        return "No order placed. Your cart is saved."
    if t in THANKS:
        return "You’re welcome. Tell me when you’d like something else."
    tracking = TRACK.fullmatch(t)
    if tracking or CANCEL.fullmatch(t):
        if not last:
            return "No previous order found."
        o = await call("track_order" if tracking else "cancel_order", order_id=last)
        emit(dict(order=o))
        return o["status"].replace("_", " ").title()
    cart = await call("view_cart")
    items = cart["items"]
    if t in ("preview", "checkout", "check out") or t in UNSURE:
        if items:
            return await preview()
        return "Your cart is empty. Which dish or cuisine would you like?"
    if t in ("cart", "show cart"):
        return summary(cart) if items else "Your cart is empty."
    if t in ("clear", "clear cart"):
        for d in items:
            await call("add_to_cart", dish_id=d["id"], quantity=0)
        return "Cart cleared."
    if re.search(r"\b(vegan|halal|kosher|sesame|mustard|celery|lupin|sulphites?)\b", t):
        return "I can’t verify that restriction from the catalogue. What else can I help with?"
    t = re.sub(r"can.t have|cannot have|intolerant to|allergy to", "avoid", t)
    if excludes_unknown(t):
        return "Which allergy should I check? I can verify dairy, egg, soy, peanut, tree nut, gluten and shellfish."
    if "usual" in t or t in ("hello", "hi", "hey"):
        usual = favourite(s)
        if t in ("hello", "hi", "hey"):
            if not usual:
                return "Which dish or cuisine sounds good?"
            return f"Your usual {usual['name']} from {c.restaurants[usual['restaurant_id']]['name']}? Say ‘my usual’ to preview it."
        if not usual:
            return "What would you like for your first order?"
        d = usual
        await call(
            "add_to_cart",
            dish_id=d["id"],
            quantity=d["quantity"],
            limits=parse(t).model_dump(),
        )
        return await preview()
    edit = t.startswith(
        ("make it", "change quantity", "swap", "replace", "remove", "less spicy")
    )
    if edit and not items:
        return "Which dish would you like to start with?"
    targets = [
        d
        for d in items
        if any(w in t.split() for w in d["name"].lower().split() if len(w) > 3)
    ]
    if edit and len(targets or items) != 1:
        return "Which cart item should I change?"
    old = (targets or items or [None])[0]
    if t.startswith("remove"):
        b = await call("add_to_cart", dish_id=old["id"], quantity=0)
        return await preview() if b["items"] else "Cart emptied."
    if t.startswith(("make it", "change quantity")) and "spicy" not in t:
        found = re.search(rf"\b({NUMBER})\b", t)
        raw = found[1] if found else "zero"
        n = int(raw) if raw.isdigit() else 2 if raw == "do" else NUMBERS.index(raw)
        if not 1 <= n <= 100:
            return "How many portions would you like? I can order 1 to 100."
        if cart["total"] + (n - old["quantity"]) * old["price"] > prefs.get(
            "max_total", p["budget"]
        ):
            return "That exceeds your meal budget. Would you like fewer portions?"
        await call(
            "add_to_cart",
            dish_id=old["id"],
            quantity=n,
            set_quantity=True,
            limits=c.Limits(**parse(t).model_dump()).model_dump(),
        )
        return await preview()
    if t in ("something nice", "something", "food", "anything") or re.search(
        r"\b(?:or|ya)\b", t
    ):
        return "Which dish or cuisine sounds good?"
    if t == "suggest for now":
        hour = (time.gmtime(time.time() + 19800)).tm_hour
        t = (
            "light breakfast idli"
            if 5 <= hour < 11
            else "light dinner"
            if 18 <= hour < 23
            else "street food"
            if 15 <= hour < 18
            else "vegetarian lunch"
        )
    if edit:
        t = re.split(r" for | with ", t)[-1]
    if re.search(r"\b(vegan|halal|kosher)\b", t):
        return "The catalogue cannot verify that restriction. Can I help with another request?"
    i = parse(t)
    if (
        re.search(r"\b(?:and|plus|aur)\b", t)
        and not i.avoid
        and len(
            set(
                re.findall(
                    r"\b(?:dosa|idli|biryani|pizza|lassi|samosa|thali|rice)\b", t
                )
            )
        )
        > 1
    ):
        return "Which dish should I add first? You can add another from the same restaurant."
    if not (
        i.dish
        or i.cuisine
        or i.restaurant
        or i.jain
        or i.spicy
        or i.vegetarian
        or edit
        or "dinner" in t
    ):
        fallback = i
        i = await groq(t, emit)
        if i:
            i.avoid += fallback.avoid
            if fallback.quantity != 1:
                i.quantity = fallback.quantity
            i.max_total = min(i.max_total, fallback.max_total)
            i.minutes = min(i.minutes, fallback.minutes)
        if not i or not (
            i.dish or i.cuisine or i.restaurant or i.jain or i.spicy or i.vegetarian
        ):
            return "Which dish or cuisine would you like?"
    if edit:
        i.minutes = min(i.minutes, prefs.get("minutes", 9999))
        i.quantity = old["quantity"]
        i.max_total = min(i.max_total, prefs.get("max_total", 100000))
        i.avoid += prefs.get("avoid", [])
        i.jain |= prefs.get("jain", False)
        i.vegetarian |= prefs.get("vegetarian", False)
    result = await select_meal(token, call, i, p, cart, old, edit, "less spicy" in t)
    if result:
        return result
    await asyncio.to_thread(save_dialogue, token, prefs=i.model_dump())
    return await preview()


async def stream(token, turn, application=None):
    q = asyncio.Queue()

    async def work():
        try:
            async with (
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=application)
                    if application
                    else None,
                    headers={"Authorization": "Bearer " + token},
                    timeout=30,
                ) as http,
                streamable_http_client(
                    "http://127.0.0.1:8000/mcp"
                    if application
                    else os.getenv("MCP_URL", "http://127.0.0.1:8000/mcp"),
                    http_client=http,
                ) as (r, w, _),
                ClientSession(r, w) as client,
            ):
                await client.initialize()

                async def call(name, **args):
                    start = time.monotonic()
                    res = await client.call_tool(name, args)
                    q.put_nowait(
                        dict(
                            tool=name,
                            ms=round((time.monotonic() - start) * 1000),
                            ok=not res.isError,
                        )
                    )
                    if res.isError:
                        raise c.Reject(res.content[0].text.split(": ")[-1])
                    return res.structuredContent

                try:
                    msg = await decide(token, turn, call, q.put_nowait)
                except c.Reject as e:
                    msg = str(e)
                except ValueError:
                    msg = "Please check your quantity, budget or allergy preferences."
                for word in msg.split(" "):
                    q.put_nowait(dict(delta=word + " "))
        except Exception:
            q.put_nowait(
                dict(delta="Unable to verify the result. Check your cart and orders.")
            )
        finally:
            q.put_nowait(None)

    task = asyncio.create_task(work())
    try:
        while (event := await q.get()) is not None:
            yield json.dumps(event) + "\n"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
