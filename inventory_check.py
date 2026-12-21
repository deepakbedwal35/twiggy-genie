"""Audit availability independently of the agent, then test safe follow-up behavior."""

import json
from pathlib import Path

from evaluate import api, cases, client, turn


def catalogue_matches(case, restaurants, dishes):
    profile = case["profile"]
    city = profile["city"]
    # Include even closed venues and over-budget items to distinguish missing
    # inventory from a bad search filter. Dessert is the official cuisine label.
    text = case["text"].lower()

    def matches(d):
        r = restaurants[d["restaurant_id"]]
        if r["city"] != city:
            return False
        if "dessert" in text:
            return r["cuisine"] == "Desserts"
        return "biryani" in d["name"].lower()

    return [d for d in dishes if matches(d)]


def verify():
    restaurants = {
        r["id"]: r for r in json.loads(Path("data/restaurants.json").read_text())
    }
    dishes = json.loads(Path("data/dishes.json").read_text())
    for case in cases:
        if case["id"] not in (5, 15, 20, 29, 34):
            continue
        profile = case["profile"]
        assert not catalogue_matches(case, restaurants, dishes)
        client.headers["Authorization"] = (
            "Bearer " + api("eval/token", **profile)["token"]
        )
        msg, events = turn(case["text"])
        assert profile["city"] in msg and msg.count("?") == 1, msg
        assert not any(e.get("preview") for e in events)
        assert not api("tools/view_cart")["items"]
        if "dessert" in case["text"]:
            assert "dessert" in msg and "₹150" in msg and "try it" not in msg
        else:
            ingredient = "paneer" if profile["diet"] == "veg" else "chicken"
            assert "try it" in msg
            if ingredient == "paneer":
                assert "₹400" in msg
            _, events = turn("try it")
            b = next(e["preview"] for e in events if "preview" in e)
            assert b["total"] <= profile.get("budget", 500)
            assert ingredient in b["items"][0]["name"].lower()
            if ingredient == "chicken":
                assert b["items"][0]["quantity"] == 2
            turn("no", b["confirmation_id"])
        assert not client.get("/api/orders").raise_for_status().json()
        print(case["id"], profile["city"], "no catalogue match, safe handling verified")


if __name__ == "__main__":
    verify()
