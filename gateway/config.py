import os
from dotenv import load_dotenv

load_dotenv()


def load_config() -> dict:
    app_id = os.getenv("LARK_APP_ID")
    app_secret = os.getenv("LARK_APP_SECRET")
    timeout = int(os.getenv("CLAUDE_TIMEOUT", "120"))
    port = int(os.getenv("PORT", "8080"))

    if not app_id or not app_secret:
        raise ValueError(
            "LARK_APP_ID and LARK_APP_SECRET must be set in .env or environment"
        )

    return {
        "app_id": app_id,
        "app_secret": app_secret,
        "claude_timeout": timeout,
        "port": port,
    }
