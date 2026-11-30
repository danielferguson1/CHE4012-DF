import copy
import math
import unittest
from pump_agent.core import REFERENCE, InputError, editable_case, validate_case


class InputValidationTests(unittest.TestCase):
    def test_reference_units(self):
        spec = validate_case(REFERENCE)
        self.assertAlmostEqual(spec["mass_flow_kg_s"], 1000 / 3600)
        self.assertAlmostEqual(spec["temperature_K"], 298.15)
        self.assertEqual(spec["outlet_pressure_Pa"], 500000)
        self.assertEqual(spec["efficiency_percent"], 75)

    def test_equivalent_units(self):
        case = copy.deepcopy(REFERENCE)
        case["temperature"] = {"value": 298.15, "unit": "K"}
        case["mass_flow"] = {"value": 1000 / 3600, "unit": "kg/s"}
        case["outlet_pressure"] = {"value": 500, "unit": "kPa(a)"}
        case["efficiency"] = {"value": 0.75, "unit": "fraction"}
        self.assertEqual(validate_case(case), validate_case(REFERENCE))

    def test_reject_missing_fields(self):
        for key in REFERENCE:
            with self.subTest(key=key):
                case = copy.deepcopy(REFERENCE)
                del case[key]
                with self.assertRaises(InputError):
                    validate_case(case)

    def test_reject_unstated_pressure_basis(self):
        for unit in ("bar", "bar(g)", "barg", "psi"):
            with self.subTest(unit=unit):
                case = copy.deepcopy(REFERENCE)
                case["outlet_pressure"]["unit"] = unit
                with self.assertRaises(InputError):
                    validate_case(case)

    def test_reject_invalid_numbers(self):
        for value in (True, "1000", None, float("nan"), float("inf"), -1, 0, 20001):
            with self.subTest(value=value):
                case = copy.deepcopy(REFERENCE)
                case["mass_flow"]["value"] = value
                with self.assertRaises(InputError):
                    validate_case(case)

    def test_reject_other_fluid_and_unknown_field(self):
        case = copy.deepcopy(REFERENCE)
        case["fluid"] = "Benzene"
        with self.assertRaises(InputError):
            validate_case(case)
        case = copy.deepcopy(REFERENCE)
        case["shell_command"] = "something"
        with self.assertRaises(InputError):
            validate_case(case)

    def test_reject_pressure_drop_and_efficiency(self):
        for field, value in (("outlet_pressure", 1), ("outlet_pressure", 0.5), ("efficiency", 0.75), ("efficiency", 101), ("temperature", 120)):
            with self.subTest(field=field, value=value):
                case = copy.deepcopy(REFERENCE)
                case[field]["value"] = value
                with self.assertRaises(InputError):
                    validate_case(case)

    def test_roundtrip(self):
        spec = validate_case(REFERENCE)
        self.assertEqual(validate_case(editable_case(spec)), spec)


if __name__ == "__main__":
    unittest.main()
