"""Shared path helper for tools/video scripts.

    from _paths import ROOT   # the repo root — resolve repo files from it, never the cwd
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
