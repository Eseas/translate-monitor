"""Monthly usage of the paid engines, counted by this app (usage.json).

Google / Azure / DeepL: characters sent, against each service's monthly free tier.
Claude: tokens and estimated cost from each response's usage, priced per model.
Only this app's calls are counted; other use of the same Google/Anthropic account is not visible here.
"""
import json
import os
import threading
import time

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "usage.json")

# Character-billed engines: monthly free characters, where this app stops in free-only mode
# (a margin below the free tier), and the price past it in USD per million characters.
#   Google Cloud Translation: 500k free, then $20/M.
#   Azure Translator: free tier (F0) 2M/month; pay-as-you-go (S1) $10/M.
#   DeepL API: Free plan 500k/month; Pro roughly $25/M plus a monthly base fee.
CHAR_PLANS = {
    "google": {"free": 500_000, "stop": 499_000, "usd_per_m": 20.0},
    "azure": {"free": 2_000_000, "stop": 1_999_000, "usd_per_m": 10.0},
    "deepl": {"free": 500_000, "stop": 499_000, "usd_per_m": 25.0},
}

# USD per million tokens: (input, output). Thinking tokens are billed as output.
CLAUDE_PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),
}
CACHE_READ_FACTOR = 0.1     # cache reads cost ~10% of input
CACHE_WRITE_FACTOR = 1.25   # 5-minute cache writes cost 125% of input

_lock = threading.Lock()


def _month():
    return time.strftime("%Y-%m")


def _load():
    try:
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


_data = _load()


def _cur():
    m = _data.setdefault(_month(), {})
    for k in (*(f"{e}_chars" for e in CHAR_PLANS), "claude_input_tokens", "claude_output_tokens", "claude_usd", "claude_calls"):
        m.setdefault(k, 0)
    return m


def _save():
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_data, f, indent=1)
    os.replace(tmp, PATH)


def add_chars(engine, chars):
    with _lock:
        _cur()[f"{engine}_chars"] += chars
        _save()


def add_claude(model, u):
    """u: the response's usage object."""
    inp_price, out_price = CLAUDE_PRICES.get(model, CLAUDE_PRICES["claude-opus-5-5"])
    inp = getattr(u, "input_tokens", 0) or 0
    out = getattr(u, "output_tokens", 0) or 0
    cread = getattr(u, "cache_read_input_tokens", 0) or 0
    cwrite = getattr(u, "cache_creation_input_tokens", 0) or 0
    usd = (inp + cread * CACHE_READ_FACTOR + cwrite * CACHE_WRITE_FACTOR) * inp_price / 1e6 + out * out_price / 1e6
    with _lock:
        m = _cur()
        m["claude_input_tokens"] += inp + cread + cwrite
        m["claude_output_tokens"] += out
        m["claude_usd"] += usd
        m["claude_calls"] += 1
        _save()


def char_cost(engine, chars):
    plan = CHAR_PLANS[engine]
    return max(0, chars - plan["free"]) * plan["usd_per_m"] / 1e6


def snapshot(claude_budget):
    with _lock:
        m = dict(_cur())
    out = {"month": _month()}
    for e, plan in CHAR_PLANS.items():
        chars = m[f"{e}_chars"]
        out[f"{e}_chars"] = chars
        out[f"{e}_free"] = plan["free"]
        out[f"{e}_limit"] = plan["stop"]
        out[f"{e}_usd"] = round(char_cost(e, chars), 4)
    return {
        **out,
        "claude_usd": round(m["claude_usd"], 4),
        "claude_budget": claude_budget,
        "claude_calls": m["claude_calls"],
        "claude_tokens": m["claude_input_tokens"] + m["claude_output_tokens"],
    }
