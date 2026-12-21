import asyncio, json, os, re, time
import httpx
from pydantic import BaseModel, Field
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import commerce as c


class Turn(BaseModel):
    text: str = Field(min_length=1, max_length=800)
    confirmation_id: str = ""


class Intent(BaseModel):
    dish: str = ""
    cuisine: str = ""
    restaurant: str = ""
    quantity: int = Field(1, ge=1, le=100)
    max_total: int = Field(100000, gt=0)
    minutes: int = Field(9999, gt=0)
    spicy: bool = False
    mild: bool = False
    vegetarian: bool = False
    jain: bool = False
    avoid: list[str] = []


async def groq(text, emit):
    keys = dict.fromkeys(
        os.getenv("GROQ_API_KEY" + suffix) for suffix in ("", "1", "2")
    )
    for key in filter(None, keys):
        try:
            return await extract(text, emit, key)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (401, 403, 408, 500, 502, 503, 504):
                break
        except httpx.TransportError:
            continue
        except (ValueError, KeyError, IndexError, TypeError):
            break
    emit(dict(notice="Groq unavailable. Try a dish name or cuisine."))
    return None


async def extract(text, emit, key):
    schema = Intent.model_json_schema()
    async with httpx.AsyncClient(timeout=8) as client:
        r = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": "Bearer " + key},
            json=dict(
                model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
                messages=[
                    dict(
                        role="system",
                        content="Extract food preferences only. Translate Hinglish into English. Use core dish keywords. Never invent preferences or approve orders.",
                    ),
                    dict(role="user", content=text),
                ],
                tools=[
                    dict(
                        type="function",
                        function=dict(name="preferences", parameters=schema),
                    )
                ],
                tool_choice="required",
                temperature=0,
            ),
        )
        data = r.raise_for_status().json()
        emit(dict(usage=data["usage"]))
        return Intent.model_validate_json(
            data["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
        )


def parse(t):
    t = t.lower()

    def number(pattern, default):
        m = re.search(pattern, t)
        return int(m[1]) if m else default

    t = (
        t.replace("biryanis", "biryani")
        .replace("dosas", "dosa")
        .replace("kam teekha", "mild")
        .replace("teekhi", "spicy")
    )
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    words = "zero one two three four five six seven eight nine ten".split()
    quantity = re.search(
        r"\b(?:(?:for|order|get|add|want)\s+|^)(\d+|"
        + "|".join(words)
        + r"|do)\b(?!\s*(?:min|rupees|rs|not))",
        t,
    )
    q = number(r"\b(\d+)\s+(?:paneer|chicken|portions|plates|dosa)", 1)
    if quantity:
        raw = quantity[1]
        q = int(raw) if raw.isdigit() else 2 if raw == "do" else words.index(raw)
    budget = number(
        r"(?:under|below|budget(?: of| is)?|within|max(?:imum)?|less than|up ?to|at most|no more than)\s*(?:₹|rs\.?|inr)?\s*(\d+)(?!\d|\s*min)",
        100000,
    )
    budget = min(
        budget,
        number(r"(?:₹|rs\.?|inr)\s*(\d+)", 100000),
        number(r"(\d+)\s*(?:rupees|se kam|tak)\b", 100000),
    )
    i = Intent(
        quantity=q,
        max_total=budget,
        minutes=number(r"(\d+)\s*min", 9999),
        spicy="spicy" in t or "teekha" in t,
        mild="light" in t or "mild" in t,
        vegetarian=bool(
            re.search(r"\bveg(etan|etarian)?\b", t.replace("non-veg", "nonveg"))
        ),
        jain="jain" in t,
    )
    allergy = r"\b(?:tree[ _-]?nuts?|groundnuts?|peanuts?|nuts?|dairy|milk|lactose|eggs?|soy(?:a)?|gluten|wheat|shellfish|cashews?|almonds?|walnuts?|prawns?|shrimp)\b"
    if re.search(
        r"allerg|intoleran|avoid |without |cannot eat|can.t eat|\bno (?!more than)|[- ]free\b",
        t,
    ):
        i.avoid = sorted(
            {c.normalize(a.replace("-", " ")) for a in re.findall(allergy, t)}
        )
    for cuisine in {r["cuisine"] for r in c.restaurants.values()}:
        if cuisine.lower().rstrip("s") in t:
            i.cuisine = cuisine
    m = re.search(r"from (.+?)(?:,|$)", t)
    if m:
        i.restaurant = m[1]
    if re.search(r"\b(?:no|avoid|without) (?:chicken|meat|fish)\b", t):
        i.vegetarian = True
    for dish in [
        "chicken biryani",
        "paneer biryani",
        "egg fried rice",
        "prawn curry",
        "dosa",
        "paneer",
        "biryani",
        "pizza",
        "idli",
        "chicken",
        "thali",
        "dal",
        "rice",
        "samosa",
        "prawn",
    ]:
        if dish in t:
            i.dish = dish
            break
    return i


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


async def decide(token, turn, call, emit):
    t = turn.text.strip().lower().rstrip(".!")
    with c.user(token) as s:
        p = s["profile"]
        last = next(reversed(s["orders"]), None)
        v = s["preview"]
        stage = s.get("stage")
        prefs = s.get("prefs", {})

    async def preview():
        b = await call("preview_order")
        with c.user(token) as state:
            state["stage"] = [b["confirmation_id"], 1]
        emit(dict(preview=b))
        return summary(b) + ". Place this order? Reply yes to confirm."

    if t in ("yes", "haan", "ha", "confirm", "yes please"):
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
            with c.user(token) as state:
                state["stage"] = [second["confirmation_id"], 2]
            emit(dict(preview=second))
            return summary(second) + ". Above ₹2,000. Reply yes again to confirm."
        o = await call("place_order", confirmation_id=k)
        emit(dict(order=o))
        return "Order placed. " + summary(o)
    with c.user(token) as state:
        state["stage"] = None
        if t in ("no", "nope", "stop"):
            state["preview"] = None
        alternative = state.pop("alternative", None)
    if t == "try it" and alternative:
        await call(
            "add_to_cart",
            dish_id=alternative[0],
            quantity=alternative[1],
            limits=alternative[2],
        )
        with c.user(token) as state:
            state["prefs"] = alternative[2]
        return await preview()
    if t in ("no", "nope", "stop"):
        return "No order placed. Your cart is saved."
    if t in ("preview", "checkout", "check out"):
        return await preview()
    if t.startswith(("track", "cancel order", "cancel my order")):
        if not last:
            return "No previous order found."
        o = await call(
            "track_order" if t.startswith("track") else "cancel_order", order_id=last
        )
        emit(dict(order=o))
        return o["status"].replace("_", " ").title()
    cart = await call("view_cart")
    items = cart["items"]
    if t in ("cart", "show cart"):
        return summary(cart) if items else "Your cart is empty."
    if t in ("clear", "clear cart"):
        for d in items:
            await call("add_to_cart", dish_id=d["id"], quantity=0)
        return "Cart cleared."
    if re.search(r"\b(vegan|halal|kosher|sesame|mustard|celery|lupin|sulphites?)\b", t):
        return "I can’t verify that restriction from the catalogue. What else can I help with?"
    t = re.sub(r"can.t have|cannot have|intolerant to|allergy to", "avoid", t)
    if (
        re.search(
            r"allerg|intoleran|avoid |without |can.t eat|\bno (?!more than)|[- ]free\b",
            t,
        )
        and not parse(t).avoid
    ):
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
        n = next(
            (
                j
                for j, w in enumerate(["zero", "one", "two", "three", "four", "five"])
                if w in t.split()
            ),
            None,
        )
        if n is None and t.split()[-1].isdigit():
            n = int(t.split()[-1])
        if not n:
            return "How many portions would you like?"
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
    avoid = c.Profile(**(p | dict(allergens=i.avoid))).allergens
    diet = "jain" if i.jain else "veg" if i.vegetarian else "nonveg"
    remaining = (
        min(i.max_total, p["budget"])
        - cart["total"]
        + (old["price"] * old["quantity"] if edit else 0)
    )
    results = await call(
        "search_restaurants",
        query=i.restaurant or i.dish,
        cuisine=i.cuisine,
        max_eta=i.minutes,
        diet=diet,
        exclude_allergens=avoid,
        min_spice=4 if i.spicy and not edit else 1,
        per_restaurant=25,
    )
    candidates = []
    for r in results["restaurants"]:
        if i.restaurant and r["name"].lower() != i.restaurant.lower():
            continue
        if (
            items
            and (not edit or len(items) > 1)
            and r["id"] != items[0]["restaurant_id"]
        ):
            continue
        for d in r["matches"]:
            if (
                i.dish.lower() not in d["name"].lower()
                or d["eta_minutes"] > i.minutes
                or not c.allowed(d, diet, avoid)
            ):
                continue
            if i.spicy and not edit and d["spice_level"] < 4:
                continue
            if edit and (
                d["id"] == old["id"]
                or "less spicy" in t
                and d["spice_level"] >= old["spice_level"]
            ):
                continue
            candidates.append(d)
    fits = [d for d in candidates if d["price"] * i.quantity <= remaining]
    if not fits:
        if candidates:
            total = min(d["price"] for d in candidates) * i.quantity
            return (
                f"₹{total} exceeds your available budget of ₹{remaining}."
                + (
                    " Above ₹2,000 I also need a second approval."
                    if total > 2000
                    else ""
                )
                + " Would you like fewer portions?"
            )
        if i.restaurant:
            return "I couldn’t find a safe match at that restaurant. Should I search other places?"
        if not edit and not items and (i.dish or i.cuisine):
            options = await call(
                "search_restaurants",
                max_price=remaining // i.quantity,
                max_eta=i.minutes,
                diet=diet,
                exclude_allergens=avoid,
                min_spice=4 if i.spicy else 1,
            )
            for venue in options["restaurants"]:
                choices = venue["matches"]
                for alt in sorted(choices, key=lambda d: -d["rating"]):
                    price = alt["price"] * i.quantity
                    if (
                        price <= remaining
                        and alt["eta_minutes"] <= i.minutes
                        and c.allowed(alt, diet, avoid)
                        and (not i.spicy or alt["spice_level"] >= 4)
                    ):
                        with c.user(token) as state:
                            state["alternative"] = [
                                alt["id"],
                                i.quantity,
                                i.model_dump(),
                            ]
                        return f"I couldn’t find a safe match. Would you like {i.quantity} × {alt['name']} for ₹{price} instead? Reply ‘try it’ to preview."
        return f"I couldn’t find a safe match within ₹{remaining} in {p['city']}. Would you like another dish?"
    d = min(
        fits,
        key=lambda d: (
            d["spice_level"] if i.mild else 0,
            -d["rating"],
            d["eta_minutes"],
        ),
    )
    await call(
        "add_to_cart",
        dish_id=d["id"],
        quantity=i.quantity,
        limits=c.Limits(**i.model_dump()).model_dump(),
        replace_dish_id=old["id"] if edit else "",
    )
    with c.user(token) as state:
        state["prefs"] = i.model_dump()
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
