"""Validated engineering inputs and project configuration. No LLM calculations."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("temperature", "inlet_pressure", "outlet_pressure", "mass_flow", "efficiency")
UNITS = {
    "temperature": ("degC", "K"),
    "inlet_pressure": ("bar(a)", "kPa(a)", "Pa(a)"),
    "outlet_pressure": ("bar(a)", "kPa(a)", "Pa(a)"),
    "mass_flow": ("kg/h", "kg/s"),
    "efficiency": ("%", "fraction"),
}
REFERENCE = {
    "fluid": "Water",
    "temperature": {"value": 25, "unit": "degC"},
    "inlet_pressure": {"value": 1, "unit": "bar(a)"},
    "outlet_pressure": {"value": 5, "unit": "bar(a)"},
    "mass_flow": {"value": 1000, "unit": "kg/h"},
    "efficiency": {"value": 75, "unit": "%"},
}


class InputError(ValueError):
    pass


def number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InputError(f"{name}: supply a numeric value, not text or a boolean.")
    value = float(value)
    if not math.isfinite(value):
        raise InputError(f"{name}: value must be finite.")
    return value


def quantity(field: str, entry: Any) -> float:
    if not isinstance(entry, dict) or set(entry) != {"value", "unit"}:
        raise InputError(f"{field}: provide both value and unit.")
    value = number(entry["value"], field)
    unit = entry["unit"]
    if unit not in UNITS[field]:
        raise InputError(f"{field}: unit must be one of {UNITS[field]}. Pressures must be absolute.")
    if field == "temperature":
        return value + 273.15 if unit == "degC" else value
    if field.endswith("pressure"):
        return value * {"bar(a)": 100000, "kPa(a)": 1000, "Pa(a)": 1}[unit]
    if field == "mass_flow":
        return value / 3600 if unit == "kg/h" else value
    return value * 100 if unit == "fraction" else value


def validate_case(data: Any) -> dict:
    required = {"fluid", *FIELDS}
    if not isinstance(data, dict) or set(data) != required:
        keys = set(data) if isinstance(data, dict) else set()
        raise InputError(f"Case fields missing: {sorted(required - keys)}; unexpected: {sorted(keys - required)}.")
    if data["fluid"] != "Water":
        raise InputError("Version 1 supports pure Water only.")
    values = {field: quantity(field, data[field]) for field in FIELDS}
    limits = {
        "temperature": (278.15, 353.15),
        "inlet_pressure": (100000, 2000000),
        "outlet_pressure": (100000, 2000000),
        "mass_flow": (1 / 3600, 20000 / 3600),
        "efficiency": (10, 100),
    }
    for field, (low, high) in limits.items():
        if not low <= values[field] <= high:
            raise InputError(f"{field} is outside the version 1 range: {low:g} to {high:g} in SI, or percent for efficiency.")
    if values["outlet_pressure"] <= values["inlet_pressure"]:
        raise InputError("A pump case requires outlet pressure greater than inlet pressure.")
    return {
        "fluid": "Water", "temperature_K": values["temperature"],
        "inlet_pressure_Pa": values["inlet_pressure"],
        "outlet_pressure_Pa": values["outlet_pressure"],
        "mass_flow_kg_s": values["mass_flow"], "efficiency_percent": values["efficiency"],
    }


def editable_case(spec: dict) -> dict:
    return {
        "fluid": "Water",
        "temperature": {"value": spec["temperature_K"], "unit": "K"},
        "inlet_pressure": {"value": spec["inlet_pressure_Pa"], "unit": "Pa(a)"},
        "outlet_pressure": {"value": spec["outlet_pressure_Pa"], "unit": "Pa(a)"},
        "mass_flow": {"value": spec["mass_flow_kg_s"], "unit": "kg/s"},
        "efficiency": {"value": spec["efficiency_percent"], "unit": "%"},
    }


def input_summary(spec: dict) -> str:
    return (f"Pure water; {spec['mass_flow_kg_s'] * 3600:.8g} kg/h; "
            f"{spec['temperature_K'] - 273.15:.8g} degC; "
            f"{spec['inlet_pressure_Pa'] / 100000:.8g} -> "
            f"{spec['outlet_pressure_Pa'] / 100000:.8g} bar absolute; "
            f"pump efficiency {spec['efficiency_percent']:.8g}%.")


def load_config(path: str | Path | None = None) -> dict:
    path = Path(path) if path else ROOT / "config.json"
    if not path.is_file():
        raise InputError("config.json is missing. Run setup.ps1 as described in the guide.")
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    required = ("mcp_command", "mcp_cwd", "ollama_url", "model", "dwsim_exe")
    for key in required:
        if key not in config:
            raise InputError(f"config.json is missing {key}.")
    from urllib.parse import urlparse
    parsed = urlparse(config["ollama_url"])
    if parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1"):
        raise InputError("This local prototype requires an HTTP Ollama URL on localhost or 127.0.0.1.")
    command = config["mcp_command"]
    if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
        raise InputError("mcp_command must be a non-empty JSON array of strings.")
    config.setdefault("solver_timeout_s", 60)
    config.setdefault("rpc_timeout_s", 120)
    config.setdefault("llm_timeout_s", 180)
    config.setdefault("auto_open_flowsheet", True)
    config["project_root"] = str(ROOT)
    return config


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
