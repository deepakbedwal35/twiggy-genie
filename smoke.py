import asyncio, httpx, os
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

url = os.getenv("BASE_URL", "http://127.0.0.1:8000")


async def smoke():
    assert httpx.post(url + "/mcp").status_code == 401
    token = httpx.post(
        url + "/api/eval/token", json=dict(city="Bengaluru", diet="veg")
    ).json()["token"]
    async with (
        streamablehttp_client(
            url + "/mcp", headers={"Authorization": "Bearer " + token}
        ) as (read, write, _),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        tools = (await client.list_tools()).tools
        assert len(tools) == 8 and all(t.outputSchema for t in tools)

        async def call(name, fail=False, **args):
            r = await client.call_tool(name, args)
            assert r.isError == fail, r.content
            return r.structuredContent

        await call("search_restaurants")
        await call("get_menu", restaurant_id="R001")
        await call("add_to_cart", dish_id="D0001")
        assert (await call("view_cart"))["total"] == 343
        await call("place_order", True, confirmation_id="bad")
        k = (await call("preview_order"))["confirmation_id"]
        i = (await call("place_order", confirmation_id=k))["order_id"]
        await call("place_order", True, confirmation_id=k)
        await call("track_order", order_id=i)
        assert (await call("cancel_order", order_id=i))["status"] == "CANCELLED"
        print("Eight MCP tools passed")


if __name__ == "__main__":
    asyncio.run(smoke())
