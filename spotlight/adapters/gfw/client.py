"""
Global Fishing Watch API v3: token and response helpers.

The token comes from GFW_TOKEN in the environment or in .env (copy .env.example to .env).
"""

import os

API = "https://gateway.api.globalfishingwatch.org/v3"


def token():
    """GFW_TOKEN from the environment or from .env. The older .gfw_token file still works."""
    t = os.environ.get("GFW_TOKEN")
    if not t and os.path.exists(".env"):
        for line in open(".env"):
            key, _, value = line.strip().partition("=")
            if key.strip() == "GFW_TOKEN":
                t = value.strip().strip('"').strip("'")
    if not t and os.path.exists(".gfw_token"):
        t = open(".gfw_token").read().strip()
    if not t:
        raise SystemExit("No GFW token: copy .env.example to .env and set GFW_TOKEN")
    return t


def headers():
    return {"Authorization": f"Bearer {token()}", "Content-Type": "application/json"}


def flatten_entries(resp):
    """GFW nests rows as entries -> [ {dataset_id: [rows...]} ]."""
    rows = []
    for e in resp.get("entries", []):
        if isinstance(e, dict):
            for v in e.values():
                if isinstance(v, list):
                    rows.extend(v)
    return rows
