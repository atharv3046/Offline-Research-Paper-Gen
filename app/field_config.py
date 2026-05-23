"""Load field-specific prompt tuning from config/fields.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
FIELDS_PATH = ROOT / "config" / "fields.yaml"

_fields_cache: dict[str, Any] | None = None


def _load_fields() -> dict[str, Any]:
    global _fields_cache
    if _fields_cache is None:
        with open(FIELDS_PATH, encoding="utf-8") as f:
            _fields_cache = yaml.safe_load(f)
    return _fields_cache


def get_available_fields() -> list[dict[str, str]]:
    """Return list of {id, name, description} for all fields."""
    data = _load_fields()
    return [
        {
            "id": field_id,
            "name": cfg.get("name", field_id),
            "description": cfg.get("description", ""),
        }
        for field_id, cfg in data.get("fields", {}).items()
    ]


def get_field_config(field_id: str) -> dict[str, Any]:
    """Get config for a field; falls back to 'general'."""
    data = _load_fields()
    fields = data.get("fields", {})
    if field_id not in fields:
        field_id = "general"
    return {"id": field_id, **fields[field_id]}


def build_field_context(field_id: str) -> str:
    """Build a context block injected into all agent prompts."""
    cfg = get_field_config(field_id)
    parts = [
        f"Research Field: {cfg.get('name', field_id)}",
        f"Domain Guidance: {cfg.get('vocabulary', '').strip()}",
    ]
    return "\n".join(p for p in parts if p)


def get_field_section_hint(field_id: str, section: str) -> str:
    """Get field-specific guidance for a pipeline section."""
    cfg = get_field_config(field_id)
    key = f"{section}_focus"
    return cfg.get(key, "").strip()
