"""Fetch only the verified challenge dataset."""

import hashlib, json, io, sys, zipfile
from pathlib import Path
import httpx

url = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip"
digest = "c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f"
if __name__ == "__main__":
    raw = (
        Path(sys.argv[1]).read_bytes()
        if len(sys.argv) > 1
        else httpx.get(url, timeout=60).raise_for_status().content
    )
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Dataset checksum mismatch")
    Path("data").mkdir(exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for key, count in dict(restaurants=120, dishes=3000, intents=40).items():
            content = archive.read(f"twiggy_genie_v1/{key}.json")
            rows = json.loads(content)
            if len(rows) != count or len({r["id"] for r in rows}) != count:
                raise ValueError(key)
            Path(f"data/{key}.json").write_bytes(content)
            print(key, count)
