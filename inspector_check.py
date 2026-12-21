"""Run with MCP Inspector v2 on PATH. The temporary config contains a disposable token."""

import json, os, subprocess, tempfile
from pathlib import Path
import httpx

url = os.getenv("BASE_URL", "http://127.0.0.1:8000")
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "config.json"
    token = (
        httpx.post(
            url + "/api/eval/token",
            json=dict(city="Bengaluru", diet="veg", budget=5000),
            timeout=30,
        )
        .raise_for_status()
        .json()["token"]
    )
    path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "twiggy": {
                        "type": "http",
                        "url": url + "/mcp",
                        "headers": {"Authorization": "Bearer " + token},
                    }
                }
            }
        )
    )

    def inspect(method, *args):
        proc = subprocess.run(
            [
                "mcp-inspector",
                "--cli",
                "--config",
                str(path),
                "--server",
                "twiggy",
                "--method",
                method,
                *args,
            ],
            capture_output=True,
            text=True,
            timeout=50,
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr.replace(token, "[redacted]")[-350:])
        return proc.stdout

    listed = inspect("tools/list")
    for name in [
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    ]:
        assert name in listed, name
    print("Inspector discovered all eight tools.")
    cart = inspect("tools/call", "--tool-name", "view_cart")
    assert "Bengaluru" in cart and "5000" in cart
    print("Authenticated view_cart returned the expected city and budget.")
