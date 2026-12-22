import hashlib
import json
import math
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from pydantic import BaseModel, EmailStr, Field, field_validator

catalogue_source = "bundled"
data = Path("data")
if os.getenv("VERCEL") and not (data / "restaurants.json").exists():
    from tempfile import mkdtemp

    from seed import seed

    data = Path(mkdtemp())
    catalogue_source = "remote"
    seed(data)


def load(name):
    return {x["id"]: x for x in json.loads((data / f"{name}.json").read_text())}


restaurants = load("restaurants")
for r in restaurants.values():
    del r["description"]
dishes = load("dishes")
by_venue = {r: [] for r in restaurants}
for dish in dishes.values():
    by_venue[dish["restaurant_id"]].append(dish)
known_allergens = {a for d in dishes.values() for a in d["allergens"]}
cities = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.076, 72.8777),
    "Delhi": (28.6139, 77.209),
    "Pune": (18.5204, 73.8567),
    "Chennai": (13.0827, 80.2707),
    "Hyderabad": (17.385, 78.4867),
}


def normalize(a):
    a = a.lower().strip().replace(" ", "_").rstrip("s")
    return {
        "milk": "dairy",
        "lactose": "dairy",
        "cashew": "tree_nut",
        "almond": "tree_nut",
        "walnut": "tree_nut",
        "prawn": "shellfish",
        "shrimp": "shellfish",
        "groundnut": "peanut",
        "treenut": "tree_nut",
        "soya": "soy",
        "wheat": "gluten",
    }.get(a, a)


class Profile(BaseModel):
    city: str
    diet: Literal["veg", "nonveg", "eggetarian", "jain"]
    allergens: list[str] = []
    budget: int = Field(500, gt=0, le=100000)
    address: str = Field("City centre", max_length=300)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)

    @field_validator("city")
    @classmethod
    def city_check(cls, v):
        v = {"bangalore": "Bengaluru", "new delhi": "Delhi", "bombay": "Mumbai"}.get(
            v.lower().strip(), v.strip()
        )
        if v.title() not in cities:
            raise ValueError("Unsupported city")
        return v.title()

    @field_validator("allergens")
    @classmethod
    def allergies(cls, v):
        values = {normalize(x) for x in v}
        if "nut" in values:
            values = (values - {"nut"}) | {"tree_nut", "peanut"}

        return sorted(values)


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class Signup(Login):
    profile: Profile


class Reject(ValueError):
    pass


def require(ok, msg):
    if not ok:
        raise Reject(msg)


def key(s):
    return hashlib.sha256(s.encode()).hexdigest()


@contextmanager
def db(read=False):
    if os.getenv("DATABASE_URL"):
        with pool().connection() as conn:
            if not read:
                conn.execute("SET LOCAL lock_timeout = '3s'")
            yield conn
        return
    if os.getenv("VERCEL"):
        raise RuntimeError("DATABASE_URL required on Vercel")
    c = sqlite3.connect(os.getenv("DB", "twiggy.db"), timeout=10)
    try:
        c.execute("BEGIN" if read else "BEGIN IMMEDIATE")
        yield c
        c.commit()
    finally:
        c.close()


from functools import lru_cache

import psycopg
from psycopg_pool import ConnectionPool


@lru_cache
def pool():
    return ConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=0,
        max_size=4,
        check=ConnectionPool.check_connection,
        timeout=6,
        kwargs={
            "prepare_threshold": None,
            "connect_timeout": 4,
            "tcp_user_timeout": 8000,
        },
    )


def sql(query):
    return query.replace("?", "%s") if os.getenv("DATABASE_URL") else query


def setup():
    with db() as c:
        pk = "BIGSERIAL" if os.getenv("DATABASE_URL") else "INTEGER"
        c.execute(
            f"CREATE TABLE IF NOT EXISTS users(id {pk} PRIMARY KEY,email TEXT UNIQUE,pw TEXT,state TEXT)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY,uid BIGINT,expires DOUBLE PRECISION)"
        )

        c.execute(
            "CREATE TABLE IF NOT EXISTS attempts(bucket TEXT PRIMARY KEY, minute BIGINT, count INTEGER)"
        )


# Public credentials for reviewers. The account holds simulated data only.
DEMO = dict(email="judge@example.com", password="twiggy-demo-2026")


def seed_demo():
    """Create the documented reviewer login once per database."""
    with db(read=True) as c:
        if c.execute(
            sql("SELECT 1 FROM users WHERE email=?"), (DEMO["email"],)
        ).fetchone():
            return
    profile = Profile(city="Bengaluru", diet="veg", allergens=["peanut"], budget=3000)
    try:
        issue(profile, Login(**DEMO))
    except Reject:
        pass  # Another replica created it first.


def permit(identity, limit=20):
    minute = int(time.time() // 60)
    with db() as conn:
        conn.execute(sql("DELETE FROM attempts WHERE minute<?"), (minute - 1,))
        n = conn.execute(
            sql("""INSERT INTO attempts(bucket,minute,count) VALUES(?,?,1)
          ON CONFLICT(bucket) DO UPDATE SET count=attempts.count+1 RETURNING count"""),
            (key(f"{minute}:{identity}"), minute),
        ).fetchone()[0]
    return n <= limit


dummy_hash = PasswordHasher().hash(secrets.token_urlsafe(32))


def issue(profile=None, login=None):
    token = secrets.token_urlsafe(32)
    email = str(login.email).lower() if login else None
    pw = PasswordHasher().hash(login.password) if login and profile else None
    with db() as c:
        if profile:
            state = dict(profile=profile.model_dump(), cart={}, orders={}, preview=None)
            try:
                uid = c.execute(
                    sql("INSERT INTO users(email,pw,state) VALUES(?,?,?) RETURNING id"),
                    (email, pw, json.dumps(state)),
                ).fetchone()[0]
            except (sqlite3.IntegrityError, psycopg.errors.UniqueViolation):
                raise Reject("Account exists")
        else:
            row = c.execute(
                sql("SELECT id,pw FROM users WHERE email=?"), (email,)
            ).fetchone()
            uid, h = row or (None, dummy_hash)
            try:
                PasswordHasher().verify(h, login.password)
            except VerifyMismatchError:
                raise Reject("Invalid login")
            require(row, "Invalid login")
        c.execute(
            sql("INSERT INTO tokens VALUES(?,?,?)"),
            (key(token), uid, time.time() + 86400),
        )
    return {"token": token}


@contextmanager
def user(token, read=False):
    lock = " FOR UPDATE OF users" if not read and os.getenv("DATABASE_URL") else ""
    with db(read) as c:
        row = c.execute(
            sql(
                "SELECT id,state FROM users JOIN tokens ON uid=id WHERE hash=? AND expires>?"
                + lock
            ),
            (key(token), time.time()),
        ).fetchone()
        require(row, "Unauthorized")
        state = json.loads(row[1])
        yield state
        if not read and json.dumps(state) != row[1]:
            c.execute(
                sql("UPDATE users SET state=? WHERE id=?"), (json.dumps(state), row[0])
            )


def allowed(d, diet, avoid):
    return (
        set(avoid) <= known_allergens
        and not set(avoid).intersection(d["allergens"])
        and (
            diet == "nonveg"
            or diet == "eggetarian"
            and d["veg_type"] != "nonveg"
            or d["veg_type"] == "veg"
            and (diet == "veg" or diet == "jain" and d["jain_friendly"])
        )
    )


def eta(r, p):
    lat, lng = cities[p["city"]]
    if p["lat"] is not None and p["lng"] is not None:
        lat, lng = p["lat"], p["lng"]
    return math.ceil(
        111
        * math.hypot(lat - r["lat"], (lng - r["lng"]) * math.cos(math.radians(lat)))
        * 2.5
    )


def menu(p, r):
    return [
        dict(d, eta_minutes=d["prep_minutes"] + eta(r, p))
        for d in by_venue[r["id"]]
        if allowed(d, p["diet"], p["allergens"])
    ]


class Limits(BaseModel):
    max_total: int = Field(100000, gt=0)
    minutes: int = Field(9999, gt=0)
    avoid: list[str] = []
    vegetarian: bool = False
    jain: bool = False


def basket(s):
    limits = Limits(**s.get("limits", {}))
    p = s["profile"]
    items = []
    ids = set()
    for i, n in s["cart"].items():
        require(i in dishes and 1 <= n <= 100, "Invalid dish or quantity")
        d = dishes[i]
        r = restaurants[d["restaurant_id"]]
        ids.add(r["id"])
        require(
            r["city"] == p["city"] and r["is_open"], "Closed or outside delivery city"
        )
        require(allowed(d, p["diet"], p["allergens"]), "Diet or allergen conflict")
        require(
            allowed(
                d,
                "jain" if limits.jain else "veg" if limits.vegetarian else "nonveg",
                limits.avoid,
            ),
            "Meal restriction conflict",
        )
        require(d["prep_minutes"] + eta(r, p) <= limits.minutes, "Delivery too late")
        items.append(dict(d, quantity=n, eta_minutes=d["prep_minutes"] + eta(r, p)))
    require(len(ids) <= 1, "Choose one restaurant per order")
    total = sum(d["quantity"] * d["price"] for d in items)
    require(
        total <= p["budget"],
        "Above profile budget. Change it explicitly in Profile first.",
    )
    require(total <= limits.max_total, "Above meal budget")
    return dict(
        items=items,
        total=total,
        address=p["address"],
        city=p["city"],
        budget=p["budget"],
        eta_minutes=max([d["eta_minutes"] for d in items], default=0),
    )


def status(o):
    return (
        "CANCELLED"
        if o.get("cancelled")
        else ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"][
            min(4, int(max(0, time.time() - o["created"]) // 20))
        ]
    )


def act(s, op, **a):
    p = s["profile"]
    if op in ("search_restaurants", "get_menu", "add_to_cart"):
        require(
            set(p["allergens"]) <= known_allergens,
            "Catalogue cannot verify an unlisted allergen. Ordering blocked.",
        )
    if op == "search_restaurants":
        words = a.get("query", "").lower().split()
        minimum = max(a.get("min_spice", 0), 4 if "spicy" in words else 0)
        words = [x for x in words if x != "spicy"]
        blocked = Profile(
            **(p | dict(allergens=a.get("exclude_allergens", [])))
        ).allergens
        require(set(blocked) <= known_allergens, "Cannot verify an unlisted allergen")
        results = []
        for r in restaurants.values():
            if (
                r["city"] != p["city"]
                or not r["is_open"]
                or a.get("cuisine", "").lower() not in r["cuisine"].lower()
                or r["rating"] < a.get("min_rating", 0)
            ):
                continue
            choices = [
                d
                for d in menu(p, r)
                if d["price"] <= min(a.get("max_price", 100000), p["budget"])
                and d["eta_minutes"] <= a.get("max_eta", 9999)
                and (not a.get("veg") or d["veg_type"] == "veg")
                and minimum <= d["spice_level"] <= a.get("max_spice", 5)
                and allowed(d, a.get("diet", "nonveg"), blocked)
                and all(
                    w in (d["name"] + " " + r["name"] + " " + r["cuisine"]).lower()
                    for w in words
                )
            ]
            if choices:
                results.append(
                    dict(
                        r,
                        eta_minutes=min(d["eta_minutes"] for d in choices),
                        min_price=min(d["price"] for d in choices),
                        matches=sorted(
                            choices, key=lambda d: (-d["rating"], d["eta_minutes"])
                        )[: a.get("per_restaurant", 3)],
                    )
                )
        return dict(restaurants=results)
    if op == "get_menu":
        r = restaurants.get(a["restaurant_id"])
        require(r and r["city"] == p["city"], "Restaurant unavailable")
        return dict(restaurant=r, dishes=menu(p, r))
    if op == "view_cart":
        return basket(s)
    if op == "add_to_cart":
        if a.get("limits"):
            lim = Limits.model_validate(a["limits"])
            prev = Limits(**s.get("limits", {}))
            lim.max_total = min(lim.max_total, prev.max_total)
            lim.minutes = min(lim.minutes, prev.minutes)
            lim.avoid = Profile(
                **(p | dict(allergens=prev.avoid + lim.avoid))
            ).allergens
            lim.jain |= prev.jain
            lim.vegetarian |= prev.vegetarian
            s["limits"] = lim.model_dump()
        i = a["dish_id"]
        n = a.get("quantity", 1)
        if a.get("replace_dish_id"):
            require(a["replace_dish_id"] in s["cart"], "Missing cart item")
            del s["cart"][a["replace_dish_id"]]
        if n == 0:
            s["cart"].pop(i, None)
        else:
            s["cart"][i] = n + (0 if a.get("set_quantity") else s["cart"].get(i, 0))
        if not s["cart"]:
            s.pop("limits", None)
        s["preview"] = None
        return basket(s)
    if op == "preview_order":
        b = basket(s)
        require(b["items"], "Empty cart")
        prior = a.get("previous_confirmation_id")
        if prior:
            v = s["preview"]
            require(
                v
                and v["confirmation_id"] == prior
                and v["expires"] > time.time()
                and v["requires_second_approval"],
                "Invalid or expired first approval",
            )
            require(
                a.get("acknowledged_total") == b["total"],
                "Confirm the exact preview total",
            )
        s["preview"] = dict(
            confirmation_id=secrets.token_urlsafe(24),
            expires=time.time() + 300,
            requires_second_approval=b["total"] > 2000 and not prior,
            second_prompt=bool(prior),
        )
        return b | s["preview"]
    if op == "place_order":
        v = s["preview"]
        used = s.get("used") or {}
        require(
            used.get("confirmation") != key(a["confirmation_id"]),
            f"Confirmation already used for order {used.get('order_id')}. Track that order instead of ordering again.",
        )
        require(
            v
            and v["confirmation_id"] == a["confirmation_id"]
            and v["expires"] > time.time(),
            "Invalid or expired confirmation",
        )
        b = basket(s)
        require(
            not v["requires_second_approval"],
            "After first consent call preview_order with previous_confirmation_id and acknowledged_total, then ask again before placement",
        )
        i = secrets.token_hex(8)
        o = dict(**b, order_id=i, created=time.time())
        s["orders"][i] = o
        s["used"] = dict(confirmation=key(a["confirmation_id"]), order_id=i)
        s.update(cart={}, preview=None, limits={}, prefs={})
        return o | dict(status="PLACED")
    if op in ("track_order", "cancel_order"):
        o = s["orders"].get(a["order_id"])
        require(o, "Order not found")
        if op == "cancel_order":
            require(status(o) in ("PLACED", "ACCEPTED"), "Cancellation window closed")
            o["cancelled"] = True
        return o | dict(status=status(o))
    raise Reject("Unknown operation")
