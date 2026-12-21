"""Extract typed preferences. This module cannot mutate carts or place orders."""

import os
import re

import httpx
from pydantic import BaseModel, Field

import commerce as c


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
