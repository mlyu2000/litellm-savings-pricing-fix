"""Verify the Cost Optimization tile's own API response (not just raw DB columns)."""
import asyncio, json, os, urllib.request

BASE = "http://127.0.0.1:4000"
KEY = os.environ["PROXY_MASTER_KEY"]


def call(path: str):
    req = urllib.request.Request(BASE + path, headers={"Authorization": f"Bearer {KEY}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


for path in [
    "/user/daily/activity?start_date=2026-08-18&end_date=2026-08-18",
]:
    try:
        d = call(path)
    except Exception as e:
        print(path, "ERR", type(e).__name__, e)
        continue
    md = d.get("metadata") or {}
    print("=== ", path)
    for k in sorted(md):
        if "compress" in k or "saving" in k or "spend" in k or "token" in k:
            print(f"  metadata.{k} = {md[k]}")
