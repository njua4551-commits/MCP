"""Dependencias X11 locales opcionales, sin cambiar la sesión del usuario."""
import os
from pathlib import Path


def prepare():
    prefix = Path.home() / ".local/opt/mcp-x11/usr"
    if prefix.is_dir():
        for name, subdir, default in (
            ("PATH", "bin", os.defpath),
            ("LD_LIBRARY_PATH", "lib", ""),
            ("GI_TYPELIB_PATH", "lib/girepository-1.0", ""),
            ("XDG_DATA_DIRS", "share", "/usr/local/share:/usr/share"),
        ):
            value = os.environ.get(name) or default
            os.environ[name] = str(prefix / subdir) + (":" + value if value else "")
