"""Orchestration tests use explicit fake services; they do not verify DWSIM or Qwen."""
import json
import shutil
import uuid
import unittest
from pathlib import Path
from unittest.mock import patch
from pump_agent import agent as module
from pump_agent.core import REFERENCE, InputError


class ReplyClient:
    def __init__(self, message):
        self.message = message
    def chat(self, messages, tools):
        return self.message


class AttemptRunClient:
    """Deliberately ignores plan-only wording to exercise the Python guard."""
    def chat(self, messages, tools):
        if messages[-1]["role"] == "user":
            return {"tool_calls": [{"function": {"name": "prepare_pump_case", "arguments": REFERENCE}}]}
        plan = json.loads(messages[-1]["content"])
        return {"tool_calls": [{"function": {"name": "run_prepared_case", "arguments": {"plan_id": plan["plan_id"]}}}]}


class AgentControlTests(unittest.TestCase):
    def setUp(self):
        self.base = (Path(__file__).resolve().parent / "test_output").resolve()
        self.tmp = self.base / uuid.uuid4().hex
        self.tmp.mkdir(parents=True)
        self.patcher = patch.object(module, "ROOT", self.tmp)
        self.patcher.start()
        self.calls = []
        def fake_backend(spec, run_dir, config, emit):
            self.calls.append(spec)
            return {"status": "passed", "inputs": spec, "results": {}, "checks": [], "errors": [], "files": {}}
        self.agent = module.PumpAgent({"auto_open_flowsheet": False},
                                     client=ReplyClient({"content": "What is the pump efficiency?"}),
                                     backend=fake_backend)

    def tearDown(self):
        self.patcher.stop()
        if self.base in self.tmp.resolve().parents:
            shutil.rmtree(self.tmp)

    def test_question_does_not_run(self):
        result = self.agent.turn("Simulate a water pump")
        self.assertEqual(self.calls, [])
        self.assertIn("No simulation was run", result["text"])

    def test_run_requires_real_plan_id(self):
        with self.assertRaises(InputError):
            self.agent.dispatch("run_prepared_case", {"plan_id": "invented"})
        self.assertEqual(self.calls, [])

    def test_plan_does_not_run(self):
        self.agent.dispatch("prepare_pump_case", REFERENCE)
        self.assertEqual(self.calls, [])

    def test_plan_is_single_use(self):
        plan = self.agent.dispatch("prepare_pump_case", REFERENCE)
        self.agent.dispatch("run_prepared_case", {"plan_id": plan["plan_id"]})
        with self.assertRaises(InputError):
            self.agent.dispatch("run_prepared_case", {"plan_id": plan["plan_id"]})
        self.assertEqual(len(self.calls), 1)

    def test_invalid_plan_clears_old_plan(self):
        self.agent.dispatch("prepare_pump_case", REFERENCE)
        with self.assertRaises(InputError):
            self.agent.dispatch("prepare_pump_case", {})
        self.assertIsNone(self.agent.pending)

    def test_new_instruction_clears_old_plan(self):
        self.agent.dispatch("prepare_pump_case", REFERENCE)
        self.agent.turn("Actually, wait. What inputs do you need?")
        self.assertIsNone(self.agent.pending)

    def test_explicit_run_it_executes_displayed_plan(self):
        self.agent.dispatch("prepare_pump_case", REFERENCE)
        result = self.agent.turn("Run it")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result["runs"][0]["status"], "passed")
        self.assertIsNone(self.agent.pending)

    def test_explicit_plan_only_blocks_adverse_model_execution(self):
        self.agent.client = AttemptRunClient()
        complete = ("Pure water at 25 degC; inlet pressure 1 bar absolute; outlet pressure 5 bar absolute; "
                    "mass flow 1000 kg/h; efficiency 75%. ")
        for instruction in ("Plan only.", "Do not run.", "Do not simulate."):
            with self.subTest(instruction=instruction):
                result = self.agent.turn(complete + instruction)
                self.assertEqual(result["runs"], [])
                self.assertEqual(self.calls, [])
                self.assertIsNotNone(self.agent.pending)
                self.assertIn("No simulation was run", result["text"])

    def test_run_it_resets_plan_only_guard_and_executes_retained_plan(self):
        self.agent.client = AttemptRunClient()
        self.agent.turn("Pure water at 25 degC; inlet pressure 1 bar absolute; outlet pressure 5 bar absolute; "
                        "mass flow 1000 kg/h; efficiency 75%. Plan only. Do not run.")
        self.assertTrue(self.agent.plan_only)
        self.assertEqual(self.calls, [])
        spec = self.agent.pending["spec"]
        result = self.agent.turn("Run it.")
        self.assertFalse(self.agent.plan_only)
        self.assertEqual(self.calls, [spec])
        self.assertEqual(result["runs"][0]["status"], "passed")
        self.assertIsNone(self.agent.pending)

    def test_double_flow_retains_other_conditions(self):
        plan = self.agent.dispatch("prepare_pump_case", REFERENCE)
        result = self.agent.dispatch("run_prepared_case", {"plan_id": plan["plan_id"]})
        changed = self.agent.dispatch("change_last_case", {"mass_flow_factor": 2})
        old = result["inputs"]
        new = changed["normalised_inputs"]
        self.assertEqual(new["mass_flow_kg_s"], 2 * old["mass_flow_kg_s"])
        for key in old:
            if key != "mass_flow_kg_s":
                self.assertEqual(old[key], new[key])

    def test_change_requires_successful_case(self):
        with self.assertRaises(InputError):
            self.agent.dispatch("change_last_case", {"mass_flow_factor": 2})

    def test_unknown_tool_cannot_execute(self):
        with self.assertRaises(InputError):
            self.agent.dispatch("run_shell", {"command": "anything"})
        self.assertEqual(self.calls, [])

    def test_failed_simulation_never_becomes_last_success(self):
        self.agent.backend = lambda spec, *args: {"status": "failed", "inputs": spec, "results": {}, "checks": [], "files": {}, "errors": ["solver error"]}
        plan = self.agent.dispatch("prepare_pump_case", REFERENCE)
        result = self.agent.dispatch("run_prepared_case", {"plan_id": plan["plan_id"]})
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(self.agent.last_result)

    def test_backend_exception_is_saved_as_failure(self):
        def fail(*args):
            raise RuntimeError("engine unavailable")
        self.agent.backend = fail
        plan = self.agent.dispatch("prepare_pump_case", REFERENCE)
        result = self.agent.dispatch("run_prepared_case", {"plan_id": plan["plan_id"]})
        self.assertEqual(result["status"], "failed")
        self.assertTrue(Path(result["files"]["report_json"]).is_file())
        self.assertIsNone(self.agent.last_result)


if __name__ == "__main__":
    unittest.main()
