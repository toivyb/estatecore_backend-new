"""Backwards-compatibility shim. Import db from extensions.py instead."""
from .extensions import db

__all__ = ["db"]
