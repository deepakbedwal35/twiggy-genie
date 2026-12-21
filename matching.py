"""Rank eligible results from MCP. An alternative is never an implicit cart edit."""

import asyncio

import commerce as c


async def select_meal(token, call, i, p, cart, old, edit, less_spicy):
    items = cart["items"]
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
                or less_spicy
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
            return await offer_alternative(token, call, i, p, remaining, diet, avoid)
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


def save_offer(token, dish, quantity, limits):
    with c.user(token) as state:
        state["alternative"] = [dish["id"], quantity, limits]


def rank_substitutes(options, request, budget, quantity):
    """Prefer shared ingredients first, then affordability, rating and ETA."""
    wanted = set(request.lower().split())

    def rank(d):
        shared = len(wanted.intersection(d["name"].lower().split()))
        return (-shared, -d["rating"], d["price"], d["eta_minutes"])

    eligible = [
        d for r in options for d in r["matches"] if d["price"] * quantity <= budget
    ]
    return sorted(eligible, key=rank)


async def offer_alternative(token, call, i, profile, remaining, diet, avoid):
    label = i.dish or i.cuisine.lower()
    city = profile["city"]
    prefix = f"I couldn’t find a safe match for {label} in {city}."
    # Never present a savoury item as a dessert or relax a dietary limit.
    if i.cuisine.lower() in {"dessert", "desserts"}:
        return f"{prefix} No eligible dessert is available within ₹{remaining}. Would you like to look for a different kind of snack?"
    response = await call(
        "search_restaurants",
        max_eta=i.minutes,
        diet=diet,
        exclude_allergens=avoid,
        min_spice=4 if i.spicy else 1,
        per_restaurant=25,
    )
    options = response["restaurants"]
    ranked = rank_substitutes(options, label, remaining, i.quantity)
    if ranked:
        alt = ranked[0]
        total = alt["price"] * i.quantity
        await asyncio.to_thread(save_offer, token, alt, i.quantity, i.model_dump())
        return f"{prefix} Would you like {i.quantity} × {alt['name']} for ₹{total} instead? Reply ‘try it’ to preview."
    singles = rank_substitutes(options, label, remaining, 1)
    if singles and i.quantity > 1:
        alt = singles[0]
        n = remaining // alt["price"]
        full = alt["price"] * i.quantity
        limit = (
            " A total above ₹2,000 would also require a second confirmation."
            if full > 2000
            else ""
        )
        await asyncio.to_thread(save_offer, token, alt, n, i.model_dump())
        return (
            f"{prefix} {i.quantity} × {alt['name']} would cost ₹{full}, above your ₹{remaining} budget."
            f"{limit} Would you like {n} × {alt['name']} for ₹{n * alt['price']} instead? Reply ‘try it’ to preview."
        )
    return f"{prefix} Would you like a different dish within ₹{remaining}?"
