"""Tests of result verification and MCP error handling; no synthetic result is used in the app."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from pump_agent.dwsim_backend import TAGS, finite, run_pump, saved_specification_checks, shaft_power_kW, verify_results
from pump_agent.mcp_client import MCPClient, MCPError


SPEC = dict(fluid="Water", temperature_K=298.15, inlet_pressure_Pa=100000.0,
            outlet_pressure_Pa=500000.0, mass_flow_kg_s=1000/3600, efficiency_percent=75.0)


def verification_fixture():
    """Deliberately artificial consistent data for testing the checks themselves."""
    m, rho, hi = SPEC["mass_flow_kg_s"], 997.0, 104.9
    power = m*400000/(rho*0.75*1000)
    results = dict(feed_mass_flow_kg_s=m, product_mass_flow_kg_s=m, inlet_temperature_K=298.15,
                   outlet_temperature_K=298.28, inlet_pressure_Pa=100000.0, outlet_pressure_Pa=500000.0,
                   shaft_power_kW=power, inlet_density_kg_m3=rho, inlet_enthalpy_kJ_kg=hi,
                   outlet_enthalpy_kJ_kg=hi+power/m, inlet_vapour_fraction=0.0)
    solve = dict(ok=True, error_count=0, errors=[], objects=[dict(name=t, calculated=True, error="") for t in TAGS])
    pump = dict(calculated=True, error="", calculation_mode="OutletPressure")
    return results, solve, pump


class EngineeringChecks(unittest.TestCase):
    def checks(self, results, solve, pump):
        return {x["name"]: x["passed"] for x in verify_results(SPEC, results, solve, pump)}

    def test_consistent_case_passes(self):
        self.assertTrue(all(self.checks(*verification_fixture()).values()))

    def test_mass_and_energy_errors_are_rejected(self):
        r, s, p = verification_fixture()
        r["product_mass_flow_kg_s"] *= 1.1
        self.assertFalse(self.checks(r, s, p)["Mass balance"])
        self.assertFalse(self.checks(r, s, p)["Adiabatic energy balance"])

    def test_wrong_specification_is_rejected(self):
        r, s, p = verification_fixture()
        r["outlet_pressure_Pa"] = 400000
        self.assertFalse(self.checks(r, s, p)["Discharge pressure readback"])
        self.assertFalse(self.checks(r, s, p)["Independent pump power calculation"])

    def test_stale_or_failed_solver_output_is_rejected(self):
        r, s, p = verification_fixture()
        s["ok"] = False
        s["objects"][0]["calculated"] = False
        p["calculated"] = False
        checks = self.checks(r, s, p)
        self.assertFalse(checks["Solver returned no errors"])
        self.assertFalse(checks["WATER-IN calculated"])
        self.assertFalse(checks["Pump result is current"])

    def test_vapour_feed_is_rejected(self):
        r, s, p = verification_fixture()
        r["inlet_vapour_fraction"] = 0.1
        self.assertFalse(self.checks(r, s, p)["Liquid inlet"])

    def test_missing_and_nonfinite_numbers_are_rejected(self):
        for value in (None, True, "NaN", float("inf"), "not a number"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                finite(value, "test")

    def test_power_units_are_converted_and_unknown_units_rejected(self):
        self.assertAlmostEqual(shaft_power_kW({"properties": {"Power Required": {"value": 150, "units": "W"}}}), 0.15)
        with self.assertRaises(ValueError):
            shaft_power_kW({"properties": {"Power Required": {"value": 150, "units": "mystery"}}})
        with self.assertRaises(ValueError):
            shaft_power_kW({"properties": {}})

    def test_saved_wrong_efficiency_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory)/"simulation.dwxml"
            path.write_text("<DWSIM_Simulation_Data><SimulationObjects><SimulationObject>"
                            "<Type>DWSIM.UnitOperations.UnitOperations.Pump</Type>"
                            "<Eficiencia>60</Eficiencia><Pout>500000</Pout>"
                            "</SimulationObject></SimulationObjects></DWSIM_Simulation_Data>", encoding="utf-8")
            checks = saved_specification_checks(path, SPEC)
            self.assertFalse(checks[0]["passed"])
            self.assertTrue(checks[1]["passed"])

    def test_invalid_input_produces_failed_report_without_engine(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            result = run_pump(dict(SPEC, temperature_K=float("nan")), Path(directory), {})
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["results"], {})
            self.assertNotIn("flowsheet", result["files"])
            self.assertIn("Non-finite", result["errors"][0])
            self.assertTrue((Path(directory)/"backend_result.json").is_file())


class MCPProtocol(unittest.TestCase):
    def test_subprocess_named_arguments_trace_and_tool_error(self):
        server = '''import sys,json
for line in sys.stdin:
    q=json.loads(line)
    if "id" not in q: continue
    method=q["method"]
    if method=="initialize": r={"serverInfo":{"name":"test","version":"1"}}
    elif method=="tools/list": r={"tools":[{"name":"test_echo"},{"name":"test_fail"}]}
    elif q["params"]["name"]=="test_fail": r={"isError":True,"content":[{"type":"text","text":"failure"}]}
    else: r={"content":[{"type":"text","text":json.dumps(q["params"]["arguments"])}]}
    print(json.dumps({"jsonrpc":"2.0","id":q["id"],"result":r}),flush=True)
'''
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            script = root / "fake_server.py"
            script.write_text(server, encoding="utf-8")
            client = MCPClient([str(Path(sys.executable).resolve()), str(script)], root,
                               root/"trace.jsonl", root/"stderr.log", timeout_s=2)
            with client:
                self.assertEqual(client.call("test_echo", name="Water", value=12), {"name":"Water", "value":12})
                with self.assertRaises(MCPError):
                    client.call("test_fail")
            self.assertIsNone(client.process)
            records = [json.loads(x) for x in (root/"trace.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any(r["payload"].get("method") == "tools/call" for r in records))

    def test_timeout_invalidates_transport_and_closes_owned_process(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            script = root/"silent_server.py"
            script.write_text("import sys,time\nfor line in sys.stdin: time.sleep(20)\n", encoding="utf-8")
            client = MCPClient([str(Path(sys.executable).resolve()), str(script)], root,
                               root/"trace.jsonl", root/"stderr.log", timeout_s=1)
            with self.assertRaisesRegex(MCPError, "timed out"):
                client.start()
            self.assertFalse(client.usable)
            self.assertIsNone(client.process)


if __name__ == "__main__":
    unittest.main()
