import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field

import commerce as c
from agent import Turn, stream

load_dotenv()
bearer = ContextVar("bearer")
snapshot = ContextVar("authenticated_snapshot")


def read_state(token):
    with c.user(token, read=True) as state:
        return state


host = os.getenv("PUBLIC_HOST") or os.getenv(
    "VERCEL_PROJECT_PRODUCTION_URL", "localhost:8000"
)
server = FastMCP(
    "Twiggy",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[
            "127.0.0.1:*",
            "localhost:*",
            host,
            os.getenv("VERCEL_URL", host),
        ],
        allowed_origins=["https://" + host, "http://localhost:*", "http://127.0.0.1:*"],
    ),
)


class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool


class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    rating: float
    prep_minutes: int
    eta_minutes: int


class Match(Restaurant):
    eta_minutes: int
    min_price: int
    matches: list[Dish]


class Results(BaseModel):
    restaurants: list[Match]


class Menu(BaseModel):
    restaurant: Restaurant
    dishes: list[Dish]


class Item(Dish):
    quantity: int


class Cart(BaseModel):
    items: list[Item]
    total: int
    address: str
    city: str
    budget: int
    eta_minutes: int


class Preview(Cart):
    confirmation_id: str
    expires: float
    requires_second_approval: bool
    second_prompt: bool = False


class Order(Cart):
    order_id: str
    status: str
    created: float


def run(op, args):
    if op in {"search_restaurants", "get_menu", "view_cart", "track_order"}:
        return c.act(snapshot.get(), op, **args)
    with c.user(bearer.get()) as s:
        return c.act(s, op, **args)


@server.tool()
def search_restaurants(
    query: str = "",
    cuisine: str = "",
    veg: bool = False,
    max_price: int = 100000,
    min_rating: float = 0,
    max_eta: int = 9999,
    min_spice: int = Field(default=0, ge=0, le=5),
    max_spice: int = Field(default=5, ge=0, le=5),
    exclude_allergens: list[str] = [],
    diet: Literal["veg", "nonveg", "jain", "eggetarian"] = "nonveg",
    per_restaurant: int = Field(default=3, ge=1, le=25),
) -> Results:
    """Open venues and top dishes filtered by profile plus optional stricter diet, allergens and spice (0-5). Prices in INR, ETA in minutes. Query matches dish, cuisine or venue keywords."""
    return Results(**run("search_restaurants", locals()))


@server.tool()
def get_menu(restaurant_id: str) -> Menu:
    """Profile-safe dishes and delivery times."""
    return Menu(**run("get_menu", locals()))


@server.tool()
async def add_to_cart(
    dish_id: str,
    quantity: int = Field(default=1, ge=0, le=100),
    set_quantity: bool = False,
    replace_dish_id: str = "",
    limits: c.Limits | None = None,
) -> Cart:
    """Add units, set an absolute quantity, remove with zero or atomically replace a dish. Put meal allergens in limits.avoid and total budget in limits.max_total."""
    return Cart(**await asyncio.to_thread(run, "add_to_cart", locals()))


@server.tool()
def view_cart() -> Cart:
    """Show current cart."""
    return Cart(**run("view_cart", {}))


@server.tool()
async def preview_order(
    previous_confirmation_id: str = "", acknowledged_total: int | None = None
) -> Preview:
    """Show quote and ask for consent. If requires_second_approval, after first yes call again with previous_confirmation_id and acknowledged_total in INR. Show new quote, ask again and use only new ID after second yes. Expires in five minutes."""
    return Preview(**await asyncio.to_thread(run, "preview_order", locals()))


@server.tool()
async def place_order(confirmation_id: str) -> Order:
    """Only after explicit approval. Above INR 2000 requires the second preview ID and second explicit yes."""
    return Order(**await asyncio.to_thread(run, "place_order", locals()))


@server.tool()
def track_order(order_id: str) -> Order:
    """Read current order status."""
    return Order(**run("track_order", locals()))


@server.tool()
async def cancel_order(order_id: str) -> Order:
    """Cancel before preparation."""
    return Order(**await asyncio.to_thread(run, "cancel_order", locals()))


mcp = server.streamable_http_app()


@asynccontextmanager
async def lifespan(app):
    await asyncio.to_thread(c.setup)
    await asyncio.to_thread(c.seed_demo)
    async with server.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan)


@app.exception_handler(c.Reject)
async def error(req, e):
    return JSONResponse(
        {"detail": str(e)}, status_code=401 if str(e) == "Unauthorized" else 400
    )


@app.middleware("http")
async def auth(req: Request, call):
    arrived = time.monotonic()
    if req.url.path in ("/api/login", "/api/signup"):
        host = req.client.host if req.client else "unknown"
        if not await asyncio.to_thread(c.permit, "auth:" + host):
            return JSONResponse({"detail": "Try again in a minute"}, 429)
    if req.url.path.startswith(("/mcp", "/api/")) and req.url.path not in (
        "/api/eval/token",
        "/api/login",
        "/api/signup",
    ):
        h = req.headers.get("authorization", "")
        token = h[7:] if h.lower().startswith("bearer ") else ""
        try:
            snapshot.set(await asyncio.to_thread(read_state, token))
        except c.Reject:
            return JSONResponse(
                {"detail": "Unauthorized"}, 401, headers={"WWW-Authenticate": "Bearer"}
            )
        bearer.set(token)
    started = time.monotonic()
    response = await call(req)
    response.headers["Server-Timing"] = (
        f"auth;dur={(started - arrived) * 1000:.1f}, app;dur={(time.monotonic() - started) * 1000:.1f}"
    )
    return response


@app.post("/api/eval/token")
def create(p: c.Profile):
    return c.issue(p)


@app.post("/api/signup")
def signup(a: c.Signup):
    return c.issue(a.profile, a)


@app.post("/api/login")
def login(a: c.Login):
    return c.issue(None, a)


@app.get("/api/profile")
def profile():
    return snapshot.get()["profile"]


@app.put("/api/profile")
def update(p: c.Profile):
    with c.user(bearer.get()) as s:
        s.update(
            profile=p.model_dump(),
            preview=None,
            cart={},
            limits={},
            prefs={},
            alternative=None,
        )
        return s["profile"]


@app.get("/api/orders")
def orders():
    return [o | dict(status=c.status(o)) for o in snapshot.get()["orders"].values()]


@app.post("/api/tools/{name}")
async def commerce(name: str, body: dict):
    try:
        _, result = await server.call_tool(name, body)
        return result
    except Exception as e:
        raise c.Reject(str(e))


@app.get("/")
def index():
    return FileResponse("index.html")


@app.get("/health")
def health():
    return {"ready": True, "catalogue": c.catalogue_source}


@app.post("/api/chat")
async def chat(turn: Turn):
    if not await asyncio.to_thread(c.permit, "chat:" + bearer.get(), 40):
        return JSONResponse(
            {"detail": "Please wait a minute before sending more messages."}, 429
        )
    return StreamingResponse(
        stream(
            bearer.get(),
            turn,
            app if os.getenv("VERCEL") or os.getenv("IN_PROCESS") else None,
        ),
        media_type="application/x-ndjson",
    )


@app.get("/api/events")
async def events():

    token = bearer.get()

    async def changes():
        last = None
        while True:
            s = await asyncio.to_thread(read_state, token)
            o = next(reversed(s["orders"].values()), None)
            if not o:
                return
            current = (o["order_id"], c.status(o)) if o else None
            if current and current != last:
                yield (
                    "data: "
                    + json.dumps(dict(order_id=current[0], status=current[1]))
                    + "\n\n"
                )
                last = current
            else:
                yield ": ping\n\n"
            if current[1] in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(4)

    return StreamingResponse(
        changes(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


app.mount("/", mcp)
