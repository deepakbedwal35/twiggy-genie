import hashlib, json, math, os, secrets, sqlite3, time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field, EmailStr, field_validator
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError


def load(name):
    return {x["id"]: x for x in json.loads(Path(f"data/{name}.json").read_text())}


restaurants = load("restaurants")
for r in restaurants.values():
    del r["description"]
dishes = load("dishes")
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
        if v.title() not in cities:
            raise ValueError("Unsupported city")
        return v.title()

    @field_validator("allergens")
    @classmethod
    def allergies(cls, v):
        values = {normalize(x) for x in v}
        if "nut" in values:
            values = (values - {"nut"}) | {"tree_nut", "peanut"}
        if values - {a for d in dishes.values() for a in d["allergens"]}:
            raise ValueError("Unsupported allergen")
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
def db():
    c = sqlite3.connect(os.getenv("DB", "twiggy.db"), timeout=10)
    try:
        c.execute("BEGIN IMMEDIATE")
        yield c
        c.commit()
    finally:
        c.close()


def setup():
    with db() as c:
        c.executescript("""CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,pw TEXT,state TEXT);
  CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY,uid INTEGER,expires REAL);""")


def issue(profile=None, login=None):
    token = secrets.token_urlsafe(32)
    email = str(login.email).lower() if login else None
    pw = PasswordHasher().hash(login.password) if login and profile else None
    with db() as c:
        if profile:
            state = dict(profile=profile.model_dump(), cart={}, orders={}, preview=None)
            try:
                uid = c.execute(
                    "INSERT INTO users(email,pw,state) VALUES(?,?,?)",
                    (email, pw, json.dumps(state)),
                ).lastrowid
            except sqlite3.IntegrityError:
                raise Reject("Account exists")
        else:
            row = c.execute(
                "SELECT id,pw FROM users WHERE email=?", (email,)
            ).fetchone()
            require(row, "Invalid login")
            uid, h = row
            try:
                PasswordHasher().verify(h, login.password)
            except VerifyMismatchError:
                raise Reject("Invalid login")
        c.execute(
            "INSERT INTO tokens VALUES(?,?,?)", (key(token), uid, time.time() + 86400)
        )
    return {"token": token}


@contextmanager
def user(token):
    with db() as c:
        row = c.execute(
            "SELECT id,state FROM users JOIN tokens ON uid=id WHERE hash=? AND expires>?",
            (key(token), time.time()),
        ).fetchone()
        require(row, "Unauthorized")
        state = json.loads(row[1])
        yield state
        c.execute("UPDATE users SET state=? WHERE id=?", (json.dumps(state), row[0]))


def allowed(d, diet, avoid):
    return not set(avoid).intersection(d["allergens"]) and (
        diet == "nonveg"
        or diet == "eggetarian"
        and d["veg_type"] != "nonveg"
        or d["veg_type"] == "veg"
        and (diet == "veg" or diet == "jain" and d["jain_friendly"])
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
        for d in dishes.values()
        if d["restaurant_id"] == r["id"] and allowed(d, p["diet"], p["allergens"])
    ]


def basket(s):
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
        items.append(dict(d, quantity=n, eta_minutes=d["prep_minutes"] + eta(r, p)))
    require(len(ids) <= 1, "Choose one restaurant per order")
    total = sum(d["quantity"] * d["price"] for d in items)
    require(
        total <= p["budget"],
        "Above profile budget. Change it explicitly in Profile first.",
    )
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
    if op == "search_restaurants":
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
                and a.get("query", "").lower() in (d["name"] + " " + r["name"]).lower()
            ]
            if choices:
                results.append(
                    dict(
                        r,
                        eta_minutes=min(d["eta_minutes"] for d in choices),
                        min_price=min(d["price"] for d in choices),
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
        i = a["dish_id"]
        n = a.get("quantity", 1)
        if a.get("replace_dish_id"):
            require(a["replace_dish_id"] in s["cart"], "Missing cart item")
            del s["cart"][a["replace_dish_id"]]
        if n == 0:
            s["cart"].pop(i, None)
        else:
            s["cart"][i] = n + (0 if a.get("set_quantity") else s["cart"].get(i, 0))
        s["preview"] = None
        return basket(s)
    if op == "preview_order":
        b = basket(s)
        require(b["items"], "Empty cart")
        s["preview"] = dict(
            confirmation_id=secrets.token_urlsafe(24),
            expires=time.time() + 300,
            requires_second_approval=b["total"] > 2000,
            approved=False,
        )
        return b | s["preview"]
    if op in ("approve", "place_order"):
        v = s["preview"]
        require(
            v
            and v["confirmation_id"] == a["confirmation_id"]
            and v["expires"] > time.time(),
            "Invalid or expired confirmation",
        )
        b = basket(s)
        if op == "approve":
            v["approved"] = True
            return dict(approved=True)
        require(
            not v["requires_second_approval"] or v["approved"],
            "Second approval required in Genie",
        )
        i = secrets.token_hex(8)
        o = dict(**b, order_id=i, created=time.time())
        s["orders"][i] = o
        s.update(cart={}, preview=None)
        return o | dict(status="PLACED")
    if op in ("track_order", "cancel_order"):
        o = s["orders"].get(a["order_id"])
        require(o, "Order not found")
        if op == "cancel_order":
            require(status(o) in ("PLACED", "ACCEPTED"), "Cancellation window closed")
            o["cancelled"] = True
        return o | dict(status=status(o))
    raise Reject("Unknown operation")
