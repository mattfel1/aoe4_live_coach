"""SambaNova Cloud calls (OpenAI-compatible API)."""
import base64
import json
import os
import re

from openai import OpenAI

def _load_dotenv(path=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")):
    """Minimal .env loader (KEY=value lines). .env is gitignored; never commit keys."""
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#"):
                os.environ.setdefault(k.strip(), v.strip().strip('"\''))


_load_dotenv()

BASE_URL = "https://api.sambanova.ai/v1"
VISION_MODEL = os.environ.get("COACH_VISION_MODEL", "gemma-4-31B-it")  # or MiniMax-M3.1-Flash
TIP_MODEL = os.environ.get("COACH_TIP_MODEL", VISION_MODEL)

_client = None


def client() -> OpenAI:
    global _client
    if _client is None:
        key = os.environ.get("SAMBANOVA_API_KEY")
        if not key:
            raise SystemExit("Set SAMBANOVA_API_KEY first.")
        _client = OpenAI(base_url=BASE_URL, api_key=key, timeout=20)
    return _client


def _img(jpeg: bytes) -> dict:
    b64 = base64.b64encode(jpeg).decode()
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}


def _json(text: str):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def _ask(model: str, content, max_tokens: int) -> str:
    r = client().chat.completions.create(
        model=model, temperature=0, max_tokens=max_tokens,
        messages=[{"role": "user", "content": content}],
    )
    return r.choices[0].message.content or ""


STATE_PROMPT = """You are reading an Age of Empires IV screenshot. Return ONLY a JSON object with
these keys, using null for anything not clearly visible:
  "in_game": true only for live gameplay (not menus, loading screen, or score screen),
  "game_time": in-game clock as "MM:SS",
  "food", "wood", "gold", "stone": current stockpile integers,
  "villagers": total villager count (integer),
  "pop", "pop_cap": integers from the population display (e.g. 45/60),
  "idle_villagers": number shown on the idle villager button, 0 if none,
  "age": 1 Dark, 2 Feudal, 3 Castle, 4 Imperial,
  "my_civ", "enemy_civ": civilization names if identifiable (loading screen, scoreboard),
  "under_attack": true if there is a visible attack alert.
Read the numbers exactly; do not guess."""


def read_state(jpeg: bytes) -> dict | None:
    return _json(_ask(VISION_MODEL, [{"type": "text", "text": STATE_PROMPT}, _img(jpeg)], 400))


def coaching_tip(jpeg: bytes, plan: dict, civs: str, history: list[str]) -> str | None:
    prompt = f"""You are an Age of Empires IV coach watching a live game. {civs}
The player's plan: {plan['name']}. {plan['desc']}
Recent state, oldest first:
{chr(10).join(history)}

Give ONE actionable tip for the next 30 seconds, max 12 words, imperative voice.
Focus on macro: build order, production, spending, scouting, next landmark, army response
to what's visible. Don't repeat things a simple alert would cover (idle vils, houses).
If everything looks on track, reply exactly: none"""
    text = _ask(TIP_MODEL, [{"type": "text", "text": prompt}, _img(jpeg)], 120).strip().strip('"')
    return None if not text or text.lower().startswith("none") else text


def recommend_plan(my_civ: str, enemy_civ: str | None, plans: dict) -> tuple[str, str] | None:
    options = "\n".join(f'- "{k}": {p["name"]}. {p["desc"]}' for k, p in plans.items())
    prompt = f"""Age of Empires IV 1v1. Player civ: {my_civ}. Opponent civ: {enemy_civ or 'unknown'}.
Choose the best opening for the player from:
{options}
Reply ONLY with JSON: {{"plan": "<key>", "reason": "<max 12 words>"}}"""
    d = _json(_ask(TIP_MODEL, prompt, 150))
    if d and d.get("plan") in plans:
        return d["plan"], str(d.get("reason", ""))
    return None
