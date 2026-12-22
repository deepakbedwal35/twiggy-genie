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
    not_spicy: bool = False
    vegetarian: bool = False
    jain: bool = False
    avoid: list[str] = []


def tidy_extraction(i):
    """Turn a course word such as "dessert" into the matching cuisine."""
    if re.fullmatch(r"(?:sweets?|desserts?|mithai|meetha)", i.dish.lower().strip()):
        i.dish, i.cuisine = "", "Desserts"
    return i


async def groq(text, emit):
    keys = dict.fromkeys(
        os.getenv("GROQ_API_KEY" + suffix) for suffix in ("", "1", "2")
    )
    for key in filter(None, keys):
        try:
            return tidy_extraction(await extract(text, emit, key))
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


NUMBERS = "zero one two three four five six seven eight nine ten".split()
NUMBER = r"\d+|" + "|".join(NUMBERS) + "|do"
# Single words that are specific enough to search on their own.
KEYWORDS = (
    "biryani dosa idli paneer pizza chicken mutton prawn crab fish noodle thali dal "
    "rice samosa salad khichdi upma manchurian bhature chaat dabeli rasmalai brownie "
    "custard jamun chikki paratha vada"
).split()
MEAT = r"\b(?:no|avoid|without)\s+(?:any\s+)?(?:chicken|meat|fish|mutton)\b"
NO_SPICE = (
    r"\b(?:not|no|less|without|avoid)\s+(?:too\s+|very\s+|so\s+|that\s+|any\s+)?"
    r"(?:spic\w+|teekh\w+)|\b(?:spicy|teekh\w+)\s+(?:nahi|nahin|mat)\b"
)
EXCLUDES = (
    r"allerg|intoleran|avoid |without |cannot eat|can.t eat"
    r"|\bno (?!more than)|[- ]free\b"
)
MINUTES = r"(\d+)\s*min\w*"
BUDGETS = (
    r"(?:under|below|budget(?: of| is)?|within|max(?:imum)?|less than|up ?to|at most"
    r"|no more than)\s*(?:₹|rs\.?|inr)?\s*(\d+)(?!\d|\s*min)",
    r"(?:₹|rs\.?|inr)\s*(\d+)",
    r"(\d+)\s*(?:rupees|se kam|tak)\b",
)


def base_name(name):
    """Drop portion labels such as (Large) from a catalogue dish name."""
    return name.lower().split(" (")[0]


def phrases():
    found = set()
    for name in {base_name(d["name"]) for d in c.dishes.values()}:
        words = name.split()
        found.add(name)
        for size in range(2, len(words)):
            for start in range(len(words) - size + 1):
                found.add(" ".join(words[start : start + size]))
    return sorted(found, key=lambda p: (-len(p), p))


FULL_NAMES = {base_name(d["name"]) for d in c.dishes.values()}
PHRASES = phrases()
VENUES = sorted(
    {r["name"].lower() for r in c.restaurants.values()}, key=lambda n: (-len(n), n)
)


def clean(t):
    t = t.lower().replace("’", "'")
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    t = re.sub(r"\b(\d+(?:\.\d+)?)k\b", lambda m: str(round(float(m[1]) * 1000)), t)
    t = re.sub(r"\bnon[ -]veg", "nonveg", t)
    t = re.sub(
        r"\b(biryani|dosa|idli|pizza|thali|samosa|salad|brownie|paratha)s\b", r"\1", t
    )
    t = re.sub(r"\b(?:something sweet|sweet dish|mithai|meetha)\b", "dessert", t)
    return t.replace("kam teekha", "mild").replace("teekhi", "spicy")


def excludes_unknown(t):
    """True when the user excludes something the catalogue cannot check."""
    t = re.sub(NO_SPICE, " ", re.sub(MEAT, " ", clean(t)))
    return bool(re.search(EXCLUDES, t)) and not parse(t).avoid


def find_venue(t):
    """Return a venue and the text without it, so its name is not read as a dish."""
    for name in VENUES:
        if re.search(rf"\b{re.escape(name)}\b", t):
            return name, re.sub(rf"\b(?:from\s+)?{re.escape(name)}\b", " ", t)
    m = re.search(
        r"\bfrom\s+(.+?)(?=,|\s+(?:under|below|within|with|for|in|max|less|up|at|no)\b|$)",
        t,
    )
    if m:
        return m[1].strip(" ."), t[: m.start()] + " " + t[m.end() :]
    return "", t


def find_dish(t):
    for phrase in PHRASES:
        if re.search(rf"\b{re.escape(phrase)}\b", t):
            return phrase
    return next((w for w in KEYWORDS if re.search(rf"\b{w}", t)), "")


def find_quantity(t):
    """Read a portion count after budgets and delivery times are removed."""
    for pattern in (*BUDGETS, MINUTES):
        t = re.sub(pattern, " ", t)
    food = "|".join(KEYWORDS + [p.split()[0] for p in PHRASES])
    m = re.search(
        rf"\b(?:for|order|get|add|want|like|need)\s+({NUMBER})\b(?!\s*not)"
        rf"|^\s*({NUMBER})\b"
        rf"|\b({NUMBER})\s+(?:x\s+|(?:plates?|portions?)\s+(?:of\s+)?)?(?:nonveg\s+|spicy\s+)?(?:{food})",
        t,
    )
    if not m:
        m = re.search(r"\b(\d+)\s+(?:portions?|plates?)\b", t)
    if not m:
        return 1, False
    raw = next(g for g in m.groups() if g)
    n = int(raw) if raw.isdigit() else 2 if raw == "do" else NUMBERS.index(raw)
    return n, m[0].lstrip().startswith("for")


def parse(t):
    t = clean(t)
    venue, t = find_venue(t)

    def number(pattern, default):
        m = re.search(pattern, t)
        return int(m[1]) if m else default

    budget = min(number(pattern, 100000) for pattern in BUDGETS)
    quantity, after_for = find_quantity(t)
    if after_for and quantity > 100:
        # "masala dosa for 300" states a price, not 300 portions.
        budget, quantity = min(budget, quantity), 1
    not_spicy = bool(re.search(NO_SPICE, t))
    i = Intent(
        restaurant=venue,
        quantity=quantity,
        max_total=budget,
        minutes=number(MINUTES, 9999),
        spicy=not not_spicy and ("spicy" in t or "teekha" in t),
        mild=not_spicy or "light" in t or "mild" in t,
        not_spicy=not_spicy,
        vegetarian=bool(re.search(r"\bveg(etarian)?\b", t) or re.search(MEAT, t)),
        jain="jain" in t,
    )
    allergy = r"\b(?:tree[ _-]?nuts?|groundnuts?|peanuts?|nuts?|dairy|milk|lactose|eggs?|soy(?:a)?|gluten|wheat|shellfish|cashews?|almonds?|walnuts?|prawns?|shrimp)\b"
    if re.search(EXCLUDES, t):
        i.avoid = sorted(
            {c.normalize(a.replace("-", " ")) for a in re.findall(allergy, t)}
        )
    wanted = re.sub(r"\b(?:no|without|avoid)\s+(?:any\s+)?\w+", " ", t)
    i.dish = find_dish(wanted)
    rest = wanted.replace(i.dish, " ") if i.dish else wanted
    for cuisine in sorted({r["cuisine"] for r in c.restaurants.values()}):
        if cuisine.lower().rstrip("s") in rest:
            i.cuisine = cuisine
    return i
