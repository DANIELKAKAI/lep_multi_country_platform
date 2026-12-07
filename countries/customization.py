"""Country-specific custom fields.

Each country can declare extra data it captures on operational records
(e.g. Essos needs ``household_size``) without a schema migration or a
country-specific code branch. The declaration lives on
``CountryConfiguration.custom_fields`` and the values on
``OperationalRecord.extra_data``.

A declaration is a list of field specs::

    [
        {"key": "household_size", "type": "integer", "required": true, "min": 1, "max": 30},
        {"key": "livelihood", "type": "choice", "options": ["farming", "fishing"]},
    ]

Both the declaration and every submitted value set are validated here, so
``extra_data`` can never accumulate unvalidated free-form JSON.
"""
from __future__ import annotations

import datetime
import re
from typing import Any

from django.core.exceptions import ValidationError

SUPPORTED_TYPES = {"string", "integer", "boolean", "date", "choice"}
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_FIELDS = 25
MAX_STRING_LENGTH = 255


def validate_field_definitions(definitions: Any) -> None:
    """Validate a country's custom field declaration (admin-time)."""
    if not isinstance(definitions, list):
        raise ValidationError("Custom fields must be a list of field definitions.")
    if len(definitions) > MAX_FIELDS:
        raise ValidationError(f"At most {MAX_FIELDS} custom fields are allowed.")

    seen: set[str] = set()
    for index, spec in enumerate(definitions):
        where = f"Field #{index + 1}"
        if not isinstance(spec, dict):
            raise ValidationError(f"{where}: must be an object.")
        key = spec.get("key")
        if not isinstance(key, str) or not KEY_RE.match(key):
            raise ValidationError(f"{where}: 'key' must be snake_case (a-z, 0-9, _), max 40 chars.")
        if key in seen:
            raise ValidationError(f"{where}: duplicate key '{key}'.")
        seen.add(key)
        if spec.get("type") not in SUPPORTED_TYPES:
            raise ValidationError(f"{where}: 'type' must be one of {sorted(SUPPORTED_TYPES)}.")
        if spec["type"] == "choice":
            options = spec.get("options")
            if not isinstance(options, list) or not options or not all(isinstance(o, str) for o in options):
                raise ValidationError(f"{where}: choice fields need a non-empty list of string 'options'.")
        unknown = set(spec) - {"key", "type", "required", "label", "options", "min", "max"}
        if unknown:
            raise ValidationError(f"{where}: unknown attributes {sorted(unknown)}.")


def _coerce(spec: dict, value: Any) -> Any:
    kind = spec["type"]
    if kind == "string":
        if not isinstance(value, str):
            raise ValueError("must be a string")
        if len(value) > MAX_STRING_LENGTH:
            raise ValueError(f"must be at most {MAX_STRING_LENGTH} characters")
        return value.strip()
    if kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("must be an integer")
        if "min" in spec and value < spec["min"]:
            raise ValueError(f"must be >= {spec['min']}")
        if "max" in spec and value > spec["max"]:
            raise ValueError(f"must be <= {spec['max']}")
        return value
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ValueError("must be true or false")
        return value
    if kind == "date":
        try:
            return datetime.date.fromisoformat(value).isoformat()
        except (TypeError, ValueError):
            raise ValueError("must be an ISO date (YYYY-MM-DD)") from None
    if kind == "choice":
        if value not in spec["options"]:
            raise ValueError(f"must be one of {spec['options']}")
        return value
    raise ValueError("unsupported field type")  # pragma: no cover - guarded by definitions


def clean_extra_data(definitions: list[dict], data: Any) -> dict:
    """Validate submitted ``extra_data`` against a country's declaration.

    Returns the cleaned dict; raises ``ValidationError`` keyed by field.
    Undeclared keys are rejected so clients cannot stash arbitrary data.
    """
    if data in (None, ""):
        data = {}
    if not isinstance(data, dict):
        raise ValidationError({"extra_data": "Must be an object."})

    specs = {spec["key"]: spec for spec in definitions}
    errors: dict[str, str] = {}
    cleaned: dict[str, Any] = {}

    for key in data:
        if key not in specs:
            errors[key] = "Unknown field for this country."

    for key, spec in specs.items():
        if key not in data or data[key] is None:
            if spec.get("required"):
                errors[key] = "This field is required for this country."
            continue
        try:
            cleaned[key] = _coerce(spec, data[key])
        except ValueError as exc:
            errors[key] = f"Value {exc}."

    if errors:
        raise ValidationError({"extra_data": [f"{k}: {v}" for k, v in sorted(errors.items())]})
    return cleaned
