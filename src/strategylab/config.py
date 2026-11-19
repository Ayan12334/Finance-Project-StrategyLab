from pathlib import Path
import time

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
INSTANCE_PATH = REPOSITORY_ROOT / "instance"
DATABASE_PATH = INSTANCE_PATH / "strategylab.sqlite3"


class Config:
    INSTANCE_PATH = str(INSTANCE_PATH)
    DATABASE_PATH = str(DATABASE_PATH)
    IDLE_TIMEOUT_SECONDS = 30 * 60
    AUTH_MAX_CONTENT_LENGTH = 64 * 1024
    EMAIL_MAX_LENGTH = 1024
    PASSWORD_MAX_LENGTH = 4096
    MAX_CONTENT_LENGTH = AUTH_MAX_CONTENT_LENGTH
    CLOCK = staticmethod(time.time)
