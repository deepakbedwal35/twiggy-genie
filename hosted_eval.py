"""Verify a deployed service with isolated test users. Record transport errors."""

import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import httpx
from evaluate import cases, run, client


def measured(case):
    client.timeout = httpx.Timeout(20)
    try:
        return run(case)
    except httpx.HTTPError as e:
        return dict(
            id=case["id"],
            success=False,
            violation=None,
            error=type(e).__name__,
            path=e.request.url.path,
        )


if __name__ == "__main__":
    if not os.getenv("BASE_URL"):
        raise SystemExit("Specify BASE_URL to run the hosted suite")
    with ProcessPoolExecutor(3) as executor:
        rows = []
        for row in executor.map(measured, cases):
            rows.append(row)
            print(row["id"], row["success"], row.get("error", ""), flush=True)
    Path("production.json").write_text(
        json.dumps(rows, indent=2, ensure_ascii=False) + "\n"
    )
    failures = {r["id"] for r in rows if "error" in r}
    retries = [measured(case) for case in cases if case["id"] in failures]
    Path("production-retries.json").write_text(
        json.dumps(retries, indent=2, ensure_ascii=False) + "\n"
    )
