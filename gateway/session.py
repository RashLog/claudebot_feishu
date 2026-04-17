import json
import shutil
from pathlib import Path

SESSIONS_FILE = Path(__file__).parent.parent / "sessions.json"


def _load_raw() -> dict:
    if not SESSIONS_FILE.exists():
        return {}
    try:
        with open(SESSIONS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        # backup corrupted file
        backup = SESSIONS_FILE.with_suffix(".json.bak")
        shutil.copy(SESSIONS_FILE, backup)
        return {}


def _save_raw(data: dict) -> None:
    with open(SESSIONS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_session(user_id: str) -> str | None:
    sessions = _load_raw()
    return sessions.get(user_id)


def save_session(user_id: str, session_id: str) -> None:
    sessions = _load_raw()
    sessions[user_id] = session_id
    _save_raw(sessions)


def clear_session(user_id: str) -> bool:
    sessions = _load_raw()
    if user_id in sessions:
        del sessions[user_id]
        _save_raw(sessions)
        return True
    return False
