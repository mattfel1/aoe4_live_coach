"""SambaNova Cloud calls (OpenAI-compatible API)."""
import base64
import json
import os
import re

from openai import APIStatusError, OpenAI

import knowledge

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
        # A late read is useless (the next screenshot is due anyway), so fail fast and don't
        # retry: the SDK default of 2 retries turned one slow request into a 60s+ stall.
        _client = OpenAI(base_url=BASE_URL, api_key=key, timeout=12, max_retries=0)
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


def _ask(model: str, content, max_tokens: int, timeout: float | None = None) -> str:
    """timeout: None = the client's (short, for HUD reads). Background calls pass longer."""
    try:
        r = client().chat.completions.create(
            model=model, temperature=0, max_tokens=max_tokens,
            **({"timeout": timeout} if timeout else {}),
            messages=[{"role": "user", "content": content}],
        )
    except APIStatusError as e:  # surface the server's reason, not just the code
        raise RuntimeError(f"{model} HTTP {e.status_code}: {e.response.text[:500]}") from None
    return r.choices[0].message.content or ""


STATE_PROMPT = """You are reading an Age of Empires IV game from a composite image:
- TOP: the full screen.
- BOTTOM-LEFT: a zoom of the resource panel (call it the panel). Read all resource numbers here.
- BOTTOM-RIGHT: a zoom of the top center of the screen, with a Roman numeral (the current age)
  and the game clock MM:SS below it. Read age and game time here.

Panel layout:
- Ignore any small bar with a number badge and a fraction like 35/50 near the top of the
  panel: that is NOT population.
- Population row (directly above the food row): a house icon then "POP/CAP" (e.g. 63/70), then a sleeping "zzz" villager
  icon followed by the IDLE villager count.
- Then four resource rows, top to bottom: food (meat), wood (log), gold (bars), stone (rocks).
  Each row: icon, the STOCKPILE number on the left, then on the right a villager icon and the
  number of VILLAGERS gathering that resource. Do not mix up these two columns.

Return ONLY a JSON object, null for anything not clearly visible:
  "in_game": true only for live gameplay (not menus, loading screen, or score screen),
  "game_time": the clock "MM:SS" from the bottom-right zoom,
  "food", "wood", "gold", "stone": stockpile numbers (left column),
  "vils_food", "vils_wood", "vils_gold", "vils_stone": villager counts (right column),
  "pop", "pop_cap": from the POP/CAP text,
  "idle_villagers": number after the zzz icon,
  "age": the Roman numeral from the bottom-right zoom as an integer (I=1, II=2, III=3, IV=4),
  "aging_up": true if the bottom-right zoom shows a landmark progress bar under the numeral,
  "my_civ", "enemy_civ": civilization names if identifiable (loading screen, scoreboard).
    {player}Player names are not civilizations,
  "under_attack": true if there is a visible attack alert.
Read numbers exactly; do not guess."""


PLAYER = os.environ.get("COACH_PLAYER", "").strip()


def read_state(composite_jpeg: bytes) -> dict | None:
    who = (f'The player being coached is named "{PLAYER}": my_civ is THEIR civ, enemy_civ the '
           "other player's. ") if PLAYER else ""
    prompt = STATE_PROMPT.replace("{player}", who)
    s = _json(_ask(VISION_MODEL, [{"type": "text", "text": prompt}, _img(composite_jpeg)], 400))
    if s:
        counts = [s.get(f"vils_{r}") for r in ("food", "wood", "gold", "stone")]
        if all(isinstance(c, int) for c in counts):
            s["villagers"] = sum(counts) + (s.get("idle_villagers") or 0)
    return s


def coaching_tip(jpeg: bytes, plan: dict, my_civ: str | None, enemy_civ: str | None,
                 age: int | None, history: list[str], notes: str = "") -> str | None:
    # Only units the player can make now or next age: keeps tips actionable and in-age.
    facts = knowledge.matchup_facts(my_civ, enemy_civ, max_age=min(4, (age or 1) + 1))
    prompt = f"""You are an Age of Empires IV coach watching a live game.
Player civ: {my_civ or 'unknown'}. Opponent civ: {enemy_civ or 'unknown'}. Player's current age: {age or '?'}.
The player's plan: {plan['name']}. {plan['desc']}

FACTS:
{facts}

{knowledge.RULES}

{notes}

Recent state, oldest first:
{chr(10).join(history)}

Give ONE actionable tip for the next minute, max 14 words, imperative voice. Priorities:
1. If enemy units are clearly visible in the screenshot, name the counter from the player's
   available units. The FACTS and the opening list what the enemy COULD build, not what is on
   screen: never name an enemy unit you can't actually see. If unsure, skip to 2.
2. Otherwise, if the player hasn't seen the enemy army or base recently, tell them to scout
   and what to look for.
3. Otherwise macro: spending, production buildings, next landmark.
Don't repeat things a simple alert covers (idle villagers, houses, floating resources).
If everything looks on track, reply exactly: none"""
    text = _ask(TIP_MODEL, [{"type": "text", "text": prompt}, _img(jpeg)], 120, timeout=30).strip().strip('"')
    return None if not text or text.lower().startswith("none") else text


def recommend_plan(my_civ: str, enemy_civ: str | None, plans: dict,
                   notes: str = "") -> tuple[str, str] | None:
    options = "\n".join(f'- "{k}": {p["name"]}. {p["desc"]}' for k, p in plans.items())
    prompt = f"""Age of Empires IV 1v1. Player civ: {my_civ}. Opponent civ: {enemy_civ or 'unknown'}.

FACTS:
{knowledge.matchup_facts(my_civ, enemy_civ, max_age=3)}

{knowledge.RULES}

{notes}

Choose the best opening for the player from:
{options}
Base the choice on the facts: which units each side has in Feudal and Castle, how they
match up under the counter rules, and the strategy triangle.
If the MAP line says it is a WATER map, "watch_for" must be about the opponent's docks/fishing
boats (a water boom) and the answer from the "Against a water boom" rules and NAVAL facts.
Reply ONLY with JSON:
{{"plan": "<key>",
  "why": "<why this opening fits THIS matchup, naming specific units from the facts, e.g. which of the player's Feudal units beat which of the opponent's. Max 25 words>",
  "watch_for": "<which opponent units or buildings to scout for, and the counter from the player's units. Max 15 words>"}}"""
    d = _json(_ask(TIP_MODEL, prompt, 250, timeout=45))  # loading screen: time to spare
    if d and d.get("plan") in plans:
        parts = [str(d.get(k, "")).strip() for k in ("why", "watch_for")]
        if parts[1]:
            parts[1] = "Watch for: " + parts[1]
        return d["plan"], " ".join(p for p in parts if p)
    return None
