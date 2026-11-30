"""Build, solve, verify and save a real water-pump case through DWSIM MCP.

This module contains no fallback simulator. A failed tool call is a failed run.
"""
from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

from .mcp_client import MCPClient, MCPError


TAGS = ("WATER-IN", "PUMP-1", "WATER-OUT", "POWER-1")
REQUIRED_TOOLS = (
    "dwsim_flowsheet_create", "dwsim_thermo_add_compounds", "dwsim_thermo_list_property_packages",
    "dwsim_thermo_set_property_package", "dwsim_stream_add_material", "dwsim_stream_add_energy",
    "dwsim_unitop_add", "dwsim_unitop_connect", "dwsim_unitop_set", "dwsim_flowsheet_check",
    "dwsim_solve_run", "dwsim_stream_get_results", "dwsim_unitop_get_results", "dwsim_flowsheet_save",
)


def finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"Missing or invalid numerical result: {label}.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Non-numerical result: {label}.") from exc
    if not math.isfinite(result):
        raise ValueError(f"Non-finite result: {label}.")
    return result


def _normalise(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def phase(stream: dict, names: tuple[str, ...]) -> dict:
    wanted = {_normalise(name) for name in names}
    matches = [p for p in stream.get("phases", []) if _normalise(p.get("name")) in wanted]
    if len(matches) != 1:
        raise ValueError("Expected one stream phase named " + "/".join(names) + "; received " +
                         repr([p.get("name") for p in stream.get("phases", [])]))
    return matches[0]


def shaft_power_kW(pump: dict) -> float:
    factors = {"kw": 1.0, "w": 0.001, "mw": 1000.0, "kj/s": 1.0, "j/s": 0.001,
               "kj/h": 1/3600.0, "kcal/h": 4.184/3600.0, "btu/h": 1.05505585262/3600.0}
    candidates = []
    for label, entry in pump.get("properties", {}).items():
        key = _normalise(label)
        if key not in {"power", "powerrequired", "powerconsumed", "shaftpower", "heatduty", "deltaq", "proppu3"}:
            continue
        if not isinstance(entry, dict):
            raise ValueError("Pump power result has no units.")
        unit = str(entry.get("units", "")).strip().lower().replace(" ", "")
        if unit not in factors:
            raise ValueError(f"Unsupported reported power unit {unit!r}; refusing to assume kW.")
        candidates.append(finite(entry.get("value"), str(label)) * factors[unit])
    if not candidates:
        raise ValueError("DWSIM did not report a recognised pump shaft-power property with units.")
    if any(not math.isclose(x, candidates[0], rel_tol=1e-8, abs_tol=1e-10) for x in candidates):
        raise ValueError("DWSIM reported inconsistent candidate shaft-power properties.")
    return candidates[0]


def extract_results(feed: dict, product: dict, pump: dict) -> dict:
    f = phase(feed, ("Mixture", "Overall", "Overall Mixture"))
    p = phase(product, ("Mixture", "Overall", "Overall Mixture"))
    liquid = phase(feed, ("Liquid", "Overall Liquid"))
    vapor = phase(feed, ("Vapor", "Vapour"))
    return {
        "feed_mass_flow_kg_s": finite(feed.get("mass_flow_kg_s"), "feed flow"),
        "product_mass_flow_kg_s": finite(product.get("mass_flow_kg_s"), "product flow"),
        "inlet_temperature_K": finite(feed.get("temperature_K"), "feed temperature"),
        "outlet_temperature_K": finite(product.get("temperature_K"), "product temperature"),
        "inlet_pressure_Pa": finite(feed.get("pressure_Pa"), "feed pressure"),
        "outlet_pressure_Pa": finite(product.get("pressure_Pa"), "product pressure"),
        "shaft_power_kW": shaft_power_kW(pump),
        "inlet_density_kg_m3": finite(liquid.get("density_kg_m3"), "liquid density"),
        "inlet_enthalpy_kJ_kg": finite(f.get("enthalpy_kJ_kg"), "feed enthalpy"),
        "outlet_enthalpy_kJ_kg": finite(p.get("enthalpy_kJ_kg"), "product enthalpy"),
        "inlet_vapour_fraction": finite(vapor.get("fraction"), "feed vapour fraction"),
    }


def verify_results(spec: dict, results: dict, solve: dict, pump: dict) -> list[dict]:
    checks = []
    def add(name, passed, actual, limit):
        checks.append({"name": name, "passed": bool(passed), "actual": actual, "limit": limit})
    add("Solver returned no errors", solve.get("ok") is True and solve.get("error_count") == 0 and not solve.get("errors"),
        {"ok": solve.get("ok"), "error_count": solve.get("error_count"), "errors": solve.get("errors")}, "ok=true and zero errors")
    statuses = {o.get("name"): o for o in solve.get("objects", [])}
    for tag in TAGS:
        obj = statuses.get(tag, {})
        add(f"{tag} calculated", obj.get("calculated") is True and not obj.get("error"),
            {"calculated": obj.get("calculated"), "error": obj.get("error")}, "calculated=true and empty error")
    add("Pump result is current", pump.get("calculated") is True and not pump.get("error"),
        {"calculated": pump.get("calculated"), "error": pump.get("error")}, "calculated=true and empty error")
    add("Pump mode", _normalise(pump.get("calculation_mode")) == "outletpressure",
        pump.get("calculation_mode"), "OutletPressure")
    for name, expected, actual, tolerance in (
        ("Feed temperature readback", spec["temperature_K"], results["inlet_temperature_K"], 1e-5),
        ("Feed pressure readback", spec["inlet_pressure_Pa"], results["inlet_pressure_Pa"], 0.1),
        ("Discharge pressure readback", spec["outlet_pressure_Pa"], results["outlet_pressure_Pa"], 0.1),
        ("Feed flow readback", spec["mass_flow_kg_s"], results["feed_mass_flow_kg_s"], max(1e-10, spec["mass_flow_kg_s"]*1e-8)),
    ):
        add(name, abs(actual-expected) <= tolerance, actual, {"target": expected, "absolute_tolerance": tolerance})
    m = results["feed_mass_flow_kg_s"]
    mo = results["product_mass_flow_kg_s"]
    rho = results["inlet_density_kg_m3"]
    power = results["shaft_power_kW"]
    add("Positive liquid density", rho > 0, rho, ">0 kg/m3")
    add("Positive feed flow", m > 0, m, ">0 kg/s")
    add("Positive pump power", power > 0, power, ">0 kW")
    add("Liquid inlet", abs(results["inlet_vapour_fraction"]) <= 1e-8,
        results["inlet_vapour_fraction"], "vapour mole fraction <=1e-8")
    mass_residual = abs(mo-m)/max(abs(m), 1e-12)
    add("Mass balance", mass_residual <= 1e-8, mass_residual, "relative residual <=1e-8")
    energy_residual = abs(mo*results["outlet_enthalpy_kJ_kg"]-m*results["inlet_enthalpy_kJ_kg"]-power)
    energy_tolerance = max(1e-6, abs(power)*0.01)
    add("Adiabatic energy balance", energy_residual <= energy_tolerance, energy_residual,
        {"absolute_tolerance_kW": energy_tolerance})
    if rho > 0 and m > 0:
        expected_power = m*(results["outlet_pressure_Pa"]-results["inlet_pressure_Pa"])/(rho*(spec["efficiency_percent"]/100.0)*1000.0)
        power_residual = abs(power-expected_power)/max(abs(expected_power), 1e-12)
        add("Independent pump power calculation", power_residual <= 0.01,
            {"DWSIM_kW": power, "reference_kW": expected_power, "relative_difference": power_residual}, "relative difference <=1 percent")
    else:
        add("Independent pump power calculation", False, "not evaluable", "positive flow and density required")
    return checks


def _validate_spec(spec: dict):
    if spec.get("fluid") != "Water":
        raise ValueError("This agent supports Water only.")
    for key in ("temperature_K", "inlet_pressure_Pa", "outlet_pressure_Pa", "mass_flow_kg_s", "efficiency_percent"):
        if finite(spec.get(key), key) <= 0:
            raise ValueError(key + " must be positive.")
    if spec["outlet_pressure_Pa"] <= spec["inlet_pressure_Pa"]:
        raise ValueError("Pump outlet pressure must exceed inlet pressure.")
    if spec["efficiency_percent"] > 100:
        raise ValueError("Pump efficiency must not exceed 100 percent.")


def check_engine(config: dict, logdir: Path) -> dict:
    """Verify the actual executable's MCP handshake and required advertised tools."""
    logdir = Path(logdir).resolve()
    logdir.mkdir(parents=True, exist_ok=True)
    with MCPClient(config["mcp_command"], config["mcp_cwd"], logdir/"mcp_trace.jsonl",
                   logdir/"mcp_stderr.log", config.get("rpc_timeout_s", 120)) as client:
        verified = [client.resolve_tool(name) for name in REQUIRED_TOOLS]
        return {"status": "passed", "server_info": client.server_info, "tool_count": len(client.tools),
                "required_tools": verified, "dwsim_version": config.get("dwsim_version", "Not reported by MCP")}


def saved_specification_checks(path: Path, spec: dict) -> list[dict]:
    """Read persisted pump specifications, including efficiency absent from MCP RO results."""
    document = ET.parse(path)
    pumps = [obj for obj in document.findall("./SimulationObjects/SimulationObject")
             if obj.findtext("Type") == "DWSIM.UnitOperations.UnitOperations.Pump"]
    if len(pumps) != 1:
        raise ValueError("Saved model does not contain exactly one pump.")
    pump = pumps[0]
    checks = []
    for label, element, expected, tolerance in (
        ("Saved efficiency readback", "Eficiencia", spec["efficiency_percent"], 1e-8),
        ("Saved outlet-pressure specification", "Pout", spec["outlet_pressure_Pa"], 0.1),
    ):
        actual = finite(pump.findtext(element), element)
        checks.append({"name": label, "passed": abs(actual-expected) <= tolerance, "actual": actual,
                       "limit": {"target": expected, "absolute_tolerance": tolerance}})
    return checks


def _json_safe(value):
    # Retain invalid diagnostic values as text; never turn them into valid-looking zeroes.
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def run_pump(spec: dict, run_dir: Path, config: dict, emit: Callable = lambda text: None) -> dict:
    run_dir = Path(run_dir).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    report = {"status": "failed", "inputs": dict(spec), "results": {}, "checks": [], "files": {},
              "engine_version": config.get("dwsim_version", "Not reported by MCP"), "errors": [], "warnings": []}
    raw = {}
    fs = None
    client = None
    saved = False
    def write_json(path, data):
        Path(path).write_text(json.dumps(_json_safe(data), indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    def save_model():
        nonlocal saved
        path = run_dir / "simulation.dwxml"
        reply = client.call("dwsim_flowsheet_save", flowsheet_id=fs, filepath=str(path), compressed=False)
        actual = Path(reply.get("saved", "")).resolve()
        if actual != path or not actual.is_file() or actual.stat().st_size == 0:
            raise MCPError("DWSIM did not save the expected non-empty flowsheet file.")
        report["files"]["flowsheet"] = str(actual)
        saved = True
    try:
        _validate_spec(spec)
        solver_timeout = int(config.get("solver_timeout_s", 60))
        if not 1 <= solver_timeout <= 600:
            raise ValueError("solver_timeout_s must be between 1 and 600 seconds.")
        if float(config.get("rpc_timeout_s", 120)) <= solver_timeout:
            raise ValueError("rpc_timeout_s must be greater than solver_timeout_s.")
        emit("Starting the DWSIM calculation engine")
        trace = run_dir / "mcp_trace.jsonl"
        stderr = run_dir / "mcp_stderr.log"
        client = MCPClient(config["mcp_command"], config["mcp_cwd"], trace, stderr, config.get("rpc_timeout_s", 120))
        client.start()
        report["server_info"] = client.server_info
        report["files"].update({"tool_trace": str(trace), "engine_log": str(stderr)})
        for tool in REQUIRED_TOOLS:
            client.resolve_tool(tool)
        write_json(run_dir / "mcp_tools.json", list(client.tools.values()))
        fs = client.call("dwsim_flowsheet_create", name="Daniel water pump")["flowsheet_id"]
        client.call("dwsim_thermo_add_compounds", flowsheet_id=fs, names=["Water"])
        packages = client.call("dwsim_thermo_list_property_packages", flowsheet_id=fs).get("property_packages", [])
        choices = [x for x in packages if _normalise(x) in {"steamtables", "steamtablesiapwsif97", "iapwsif97steamtables"}]
        if len(choices) != 1:
            choices = [x for x in packages if "steamtables" in _normalise(x) and "seawater" not in _normalise(x)]
        if len(choices) != 1:
            raise MCPError("Could not uniquely identify Steam Tables in DWSIM's advertised property packages.")
        client.call("dwsim_thermo_set_property_package", flowsheet_id=fs, name=choices[0])
        report["property_package"] = choices[0]
        emit("Building the feed stream, pump, product stream and energy stream")
        client.call("dwsim_stream_add_material", flowsheet_id=fs, name="WATER-IN", temperature_K=spec["temperature_K"],
                    pressure_Pa=spec["inlet_pressure_Pa"], mass_flow_kg_s=spec["mass_flow_kg_s"], composition={"Water": 1.0})
        client.call("dwsim_stream_add_material", flowsheet_id=fs, name="WATER-OUT")
        client.call("dwsim_stream_add_energy", flowsheet_id=fs, name="POWER-1")
        client.call("dwsim_unitop_add", flowsheet_id=fs, type="Pump", name="PUMP-1")
        client.call("dwsim_unitop_connect", flowsheet_id=fs, unitop="PUMP-1", feed_stream="WATER-IN",
                    product_stream="WATER-OUT", energy_feed="POWER-1")
        applied = client.call("dwsim_unitop_set", flowsheet_id=fs, name="PUMP-1",
                    properties={"CalcMode": "OutletPressure", "Pout": spec["outlet_pressure_Pa"], "Eficiencia": spec["efficiency_percent"]})
        raw["applied_pump_inputs"] = applied
        if len(applied.get("applied", [])) != 3:
            raise MCPError("DWSIM did not acknowledge all three pump specifications.")
        try:
            client.resolve_tool("dwsim_graphic_edit")
            for tag, x, y in [("WATER-IN", 50, 100), ("PUMP-1", 220, 100), ("WATER-OUT", 400, 100), ("POWER-1", 200, 260)]:
                client.call("dwsim_graphic_edit", flowsheet_id=fs, name=tag, x=x, y=y)
        except MCPError as exc:
            report["warnings"].append("Diagram layout was not applied: " + str(exc))
        raw["precheck"] = client.call("dwsim_flowsheet_check", flowsheet_id=fs)
        if int(raw["precheck"].get("blockers", 0)) > 0:
            raise MCPError("DWSIM pre-solve check found blockers: " + json.dumps(raw["precheck"]))
        emit("Running DWSIM and reading its calculated results")
        raw["solve"] = client.call("dwsim_solve_run", flowsheet_id=fs, timeout_s=solver_timeout)
        if raw["solve"].get("ok") is not True or raw["solve"].get("error_count") != 0 or raw["solve"].get("errors"):
            raise MCPError("DWSIM solver reported failure: " + json.dumps(raw["solve"]))
        raw["feed"] = client.call("dwsim_stream_get_results", flowsheet_id=fs, name="WATER-IN")
        raw["product"] = client.call("dwsim_stream_get_results", flowsheet_id=fs, name="WATER-OUT")
        raw["pump"] = client.call("dwsim_unitop_get_results", flowsheet_id=fs, name="PUMP-1")
        report["results"] = extract_results(raw["feed"], raw["product"], raw["pump"])
        emit("Checking input readback, liquid phase, mass balance, energy balance and pump power")
        report["checks"] = verify_results(spec, report["results"], raw["solve"], raw["pump"])
        save_model()
        report["checks"].extend(saved_specification_checks(Path(report["files"]["flowsheet"]), spec))
        try:
            client.resolve_tool("dwsim_graphic_screenshot_to_file")
            png = run_dir / "flowsheet.png"
            client.call("dwsim_graphic_screenshot_to_file", flowsheet_id=fs, file_path=str(png))
            if png.is_file() and png.stat().st_size > 0:
                report["files"]["diagram"] = str(png)
        except MCPError as exc:
            report["warnings"].append("DWSIM diagram export unavailable: " + str(exc))
        failed = [c["name"] for c in report["checks"] if not c["passed"]]
        if failed:
            report["errors"].append("Verification failed: " + "; ".join(failed))
        else:
            report["status"] = "passed"
            emit("Simulation completed and all engineering checks passed")
    except Exception as exc:
        report["errors"].append(str(exc))
        emit("Simulation failed: " + str(exc))
        if fs and client and not saved:
            try:
                save_model()
            except Exception as save_exc:
                report["warnings"].append("Failed case could not be saved: " + str(save_exc))
    finally:
        if fs and client:
            try:
                client.call("dwsim_flowsheet_close", flowsheet_id=fs)
            except Exception:
                pass
        if client:
            try:
                client.close()
            except Exception as close_exc:
                report["warnings"].append("DWSIM process cleanup reported: " + str(close_exc))
        raw_path = run_dir / "raw_dwsim_results.json"
        write_json(raw_path, raw)
        report["files"]["raw_results"] = str(raw_path)
        write_json(run_dir / "backend_result.json", report)
    return report
