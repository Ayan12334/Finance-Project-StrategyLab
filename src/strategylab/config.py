import os
from pathlib import Path
import time

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
INSTANCE_PATH = REPOSITORY_ROOT / "instance"
DATABASE_PATH = INSTANCE_PATH / "strategylab.sqlite3"
PRIVATE_DATA_PATH = REPOSITORY_ROOT / "data" / "private"


class Config:
    INSTANCE_PATH = str(INSTANCE_PATH)
    DATABASE_PATH = str(DATABASE_PATH)
    DATASET_DATA_DIR = os.environ.get("STRATEGYLAB_DATA_DIR", str(PRIVATE_DATA_PATH / "iitu"))
    IDLE_TIMEOUT_SECONDS = 30 * 60
    AUTH_MAX_CONTENT_LENGTH = 64 * 1024
    EMAIL_MAX_LENGTH = 1024
    PASSWORD_MAX_LENGTH = 4096
    MAX_CONTENT_LENGTH = AUTH_MAX_CONTENT_LENGTH
    CLOCK = staticmethod(time.time)
