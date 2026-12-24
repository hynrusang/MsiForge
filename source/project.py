import os
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
RESOURCE_DIR = ROOT_DIR / "resource"
CONFIG_FILE = RESOURCE_DIR / "config.json"
LOCALE_DIR = RESOURCE_DIR / "locale"
WEB_DIR = RESOURCE_DIR / "web"
WEB_INDEX = WEB_DIR / "index.html"
TARGET_DIR = ROOT_DIR / "target"
BUILD_DIR = ROOT_DIR / ".installer_build"
TOOLS_DIR = ROOT_DIR / ".installer_tools"
LOCAL_APP_DATA_DIR = Path(os.environ["LOCALAPPDATA"])
APP_DATA_DIR = LOCAL_APP_DATA_DIR / "MSI Forge"
SETTINGS_FILE = APP_DATA_DIR / "settings.json"
