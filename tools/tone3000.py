"""
What a TONE3000 NAM model captures, from the model number or file name a NAM
Loader block points at.

    python3 tools/cli.py nam 404427                 # or 404427.nam, or a full path
    python3 tools/cli.py nam --key t3k_cs_... 404427   # check and save the API key, then look up
    python3 tools/cli.py nam --forget                  # delete the saved key

Darkglass Suite's own cache on this computer is tried first. Anything it does not
hold comes from the TONE3000 API, which needs the player's secret key, created
once at tone3000.com under Settings > API.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = ROOT / ".tone3000-key"
API = "https://www.tone3000.com/api/v1"

# TONE3000 gear 값별 스피커 포함 여부
SPEAKER = {
    "amp-cab": "includes a speaker: no cab block needed after it",
    "full-rig": "includes a speaker: no cab block needed after it",
    "amp": "no speaker in the capture: a cab block or a real cabinet has to follow",
    "pedal": "a pedal, no speaker: a cab block or a real cabinet has to follow somewhere",
    "outboard": "studio outboard, no speaker",
    "preamp": "a preamp, no speaker: a cab block or a real cabinet has to follow",
    "cab": "a speaker cabinet",
    "ir": "a speaker cabinet impulse response",
}


def _suite_config() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path.home() / ".config"
    return base / "Darkglass Suite" / "config.json"


def _suite_tones() -> list[dict]:
    """Suite 가 TONE3000 에서 받아 둔 톤 목록. 없거나 형식이 다르면 빈 목록"""
    try:
        config = json.loads(_suite_config().read_text(encoding="utf-8"))
        anagram = json.loads(config["persist:anagramReducer"])
        return json.loads(anagram["t3k"]).get("tones") or []
    except (OSError, KeyError, TypeError, ValueError):
        return []


def from_suite(model: str) -> tuple[dict, str] | None:
    for tone in _suite_tones():
        for m in tone.get("a2_models") or tone.get("models") or []:
            if str(m.get("id")) == model or m.get("name") == model:
                return tone, m.get("name") or ""
    return None


class Tone3000Client:
    """TONE3000 REST API. 사용자 본인의 secret key 로 Bearer 인증"""

    def __init__(self, key: str) -> None:
        self.key = key

    def _get(self, path: str) -> dict:
        req = urllib.request.Request(f"{API}{path}", headers={
            "Authorization": f"Bearer {self.key}", "User-Agent": "anagram-tone-maker"})
        try:
            with urllib.request.urlopen(req, timeout=15) as res:
                return json.load(res)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise RuntimeError("TONE3000 refused the API key. Create a new secret key at "
                                   "tone3000.com > Settings > API and save it with --key.") from None
            if exc.code == 404:
                raise RuntimeError(f"TONE3000 has nothing at {path}.") from None
            raise

    def user(self) -> dict:
        return self._get("/user")

    def lookup(self, model_id: str) -> tuple[dict, str]:
        model = self._get(f"/models/{model_id}")
        return self._get(f"/tones/{model['tone_id']}"), model.get("name") or ""


def has_key() -> bool:
    return bool(os.environ.get("TONE3000_API_KEY")) or KEY_FILE.exists()


def save_key(key: str) -> str:
    """키를 확인한 뒤 저장하고 계정 이름 반환"""
    key = key.strip()
    if not key.startswith("t3k_cs_"):
        raise RuntimeError("That is not a TONE3000 secret key. It starts with t3k_cs_.")
    user = Tone3000Client(key).user()
    KEY_FILE.write_text(key + "\n", encoding="utf-8")
    return user.get("username") or ""


def _key() -> str:
    if os.environ.get("TONE3000_API_KEY"):
        return os.environ["TONE3000_API_KEY"]
    return KEY_FILE.read_text(encoding="utf-8").strip() if KEY_FILE.exists() else ""


def _model_ref(arg: str) -> str:
    return re.sub(r"\.nam$", "", Path(arg.replace("\\", "/")).name.strip())


def describe(tone: dict, model_name: str, source: str) -> str:
    gear = tone.get("gear") or ""
    makes = ", ".join(m.get("name", "") for m in tone.get("makes") or [] if m.get("name"))
    tags = ", ".join(t.get("name", "") for t in tone.get("tags") or [] if t.get("name"))
    desc = re.sub(r"\s+", " ", tone.get("description") or "").strip()
    lines = [
        f"Tone      {tone.get('title', '').strip()}",
        f"Model     {model_name}",
        f"Gear      {gear}" + (f" - {SPEAKER[gear]}" if gear in SPEAKER else ""),
        f"Captures  {makes}" if makes else "",
        f"Tags      {tags}" if tags else "",
        f"About     {desc[:500]}" if desc else "",
        f"Page      {tone.get('url', '')}" if tone.get("url") else "",
        f"Source    {source}",
    ]
    return "\n".join(line for line in lines if line)


def run(args: list[str]) -> int:
    key_arg = args[args.index("--key") + 1] if "--key" in args else None
    refs = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] != "--key")]
    if "--forget" in args:
        KEY_FILE.unlink(missing_ok=True)
        print("Deleted the TONE3000 key.")
        return 0
    if key_arg:
        print(f"Saved the TONE3000 key for {save_key(key_arg)}.")
        if not refs:
            return 0
    key = _key()
    status = 0
    for ref in refs:
        model = _model_ref(ref)
        hit = from_suite(model)
        if hit:
            print(describe(*hit, "Darkglass Suite's cache on this computer"))
        elif not model.isdigit():
            print(f"{model}: not in Darkglass Suite's cache, and only a model number can be looked up online.")
            status = 1
        elif not key:
            print(f"{model}: not in Darkglass Suite's cache on this computer. Looking it up online needs a "
                  "TONE3000 secret key: create one at tone3000.com > Settings > API, then run "
                  "`cli.py nam --key <key> " + model + "`.")
            status = 1
        else:
            print(describe(*Tone3000Client(key).lookup(model), "TONE3000 API"))
        print()
    return status
