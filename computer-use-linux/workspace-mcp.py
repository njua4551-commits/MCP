#!/usr/bin/env python3
"""Entrada compatible con las instalaciones Linux anteriores al kit compartido."""
from pathlib import Path
import runpy

runpy.run_path(str(Path(__file__).resolve().parents[1] / "mcp-portatil/workspace.py"), run_name="__main__")
