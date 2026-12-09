"""aoe4world.com public API: exact civs for the game being played (ranked/quick match only).

Far more reliable than reading civ names off the loading screen with the vision model.
"""
import json
import urllib.request

API = "https://aoe4world.com/api/v0/players/{pid}/games/last"


def current_game(profile_id: str, timeout: float = 10) -> dict | None:
    """The player's ongoing game as {"game_id", "kind", "me", "allies", "enemies"} (civ names),
    or None if no game is in progress (or aoe4world doesn't have it yet)."""
    req = urllib.request.Request(API.format(pid=profile_id), headers={"User-Agent": "aoe4-coach"})
    d = json.load(urllib.request.urlopen(req, timeout=timeout))
    if not d.get("ongoing"):
        return None
    pid = int(profile_id)
    my_team = next((t for t in d.get("teams", []) if any(p.get("profile_id") == pid for p in t)), None)
    if my_team is None:
        return None
    me = next(p for p in my_team if p.get("profile_id") == pid)
    return {
        "game_id": d.get("game_id"),
        "kind": d.get("kind"),
        "map": d.get("map"),
        "me": me.get("civilization"),
        "allies": [p.get("civilization") for p in my_team if p is not me],
        "enemies": [p.get("civilization") for t in d["teams"] if t is not my_team for p in t],
    }
