import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'agent_project'))
from pump_agent.core import REFERENCE, InputError, validate_case
from pump_agent.grounding import validate_new_case, validate_changes

BASE = 'Simulate pure water at 25 degrees C and 1 bar absolute, flowing at 1,000 kg/h. Pump it to 5 bar absolute with 75 percent efficiency.'

class GroundingTests(unittest.TestCase):
    def test_complete_natural(self):
        validate_new_case(REFERENCE, BASE)

    def test_complete_labelled(self):
        validate_new_case(REFERENCE, 'Pure water; temperature 25 C; inlet pressure 1 bar(a); outlet pressure 5 bara; mass flow 1000 kg/hr; efficiency 75%.')

    def test_complete_si(self):
        validate_new_case(REFERENCE, 'Water; temperature 298.15 K; inlet pressure 100000 Pa absolute; outlet pressure 500 kPa(a); mass flow 0.2777777777777778 kg/s; efficiency 0.75 fraction.')

    def test_missing_efficiency(self):
        with self.assertRaises(InputError):
            validate_new_case(REFERENCE, BASE.replace(' with 75 percent efficiency', ''))

    def test_ambiguous_outlet(self):
        data = copy.deepcopy(REFERENCE)
        data['outlet_pressure']['value'] = 8
        with self.assertRaises(InputError):
            validate_new_case(data, BASE.replace('5 bar absolute', '8'))

    def test_fluid_substitution(self):
        with self.assertRaises(InputError):
            validate_new_case(REFERENCE, BASE.replace('pure water', 'benzene'))

    def test_missing_fluid(self):
        with self.assertRaises(InputError):
            validate_new_case(REFERENCE, BASE.replace('pure water', 'the liquid'))

    def test_wrong_inlet(self):
        data = copy.deepcopy(REFERENCE)
        data['inlet_pressure']['value'] = 2
        with self.assertRaises(InputError):
            validate_new_case(data, BASE)

    def test_gauge_is_not_absolute(self):
        with self.assertRaises(InputError):
            validate_new_case(REFERENCE, BASE.replace('5 bar absolute', '5 bar gauge'))

    def test_efficiency_clarification(self):
        validate_new_case(REFERENCE, [BASE.replace(' with 75 percent efficiency', ''), 'Efficiency is 75%.'])

    def test_standalone_efficiency_clarification(self):
        validate_new_case(REFERENCE, [BASE.replace(' with 75 percent efficiency', ''), '75%'])

    def test_purity_is_not_efficiency(self):
        data = copy.deepcopy(REFERENCE)
        data['efficiency']['value'] = 99
        with self.assertRaises(InputError):
            validate_new_case(data, BASE.replace('pure water', 'water purity 99%').replace(' with 75 percent efficiency', ''))

    def test_latest_temperature_correction(self):
        data = copy.deepcopy(REFERENCE)
        data['temperature']['value'] = 30
        validate_new_case(data, [BASE, 'Actually temperature is 30 degC.'])
        with self.assertRaises(InputError):
            validate_new_case(REFERENCE, [BASE, 'Actually temperature is 30 degC.'])

    def test_latest_outlet_correction(self):
        data = copy.deepcopy(REFERENCE)
        data['outlet_pressure']['value'] = 6
        validate_new_case(data, [BASE, 'Actually outlet pressure is 6 bar absolute.'])

    def test_doubled_flow(self):
        validate_changes({'mass_flow_factor': 2}, 'Double the water flow and run again.', validate_case(REFERENCE))

    def test_halved_flow(self):
        validate_changes({'mass_flow_factor': .5}, 'Halve the flow.', validate_case(REFERENCE))

    def test_arbitrary_factor(self):
        validate_changes({'mass_flow_factor': 1.5}, 'Multiply the flow by 1.5.', validate_case(REFERENCE))

    def test_factor_wrong_subject(self):
        with self.assertRaises(InputError):
            validate_changes({'mass_flow_factor': 2}, 'Double the pressure.', validate_case(REFERENCE))

    def test_changed_outlet(self):
        validate_changes({'outlet_pressure': {'value': 8, 'unit': 'bar(a)'}}, 'Change the outlet pressure to 8 bar absolute.', validate_case(REFERENCE))

    def test_changed_inlet(self):
        validate_changes({'inlet_pressure': {'value': 2, 'unit': 'bar(a)'}}, 'Change the inlet pressure to 2 bar absolute.', validate_case(REFERENCE))

    def test_changed_pressure_wrong_subject(self):
        with self.assertRaises(InputError):
            validate_changes({'outlet_pressure': {'value': 2, 'unit': 'bar(a)'}}, 'Change the inlet pressure to 2 bar absolute.', validate_case(REFERENCE))

    def test_unlabelled_changed_pressure(self):
        with self.assertRaises(InputError):
            validate_changes({'outlet_pressure': {'value': 8, 'unit': 'bar(a)'}}, 'Change the pressure to 8 bar absolute.', validate_case(REFERENCE))

    def test_changed_ambiguous_pressure(self):
        with self.assertRaises(InputError):
            validate_changes({'outlet_pressure': {'value': 8, 'unit': 'bar(a)'}}, 'Change the pressure to 8.', validate_case(REFERENCE))

    def test_omitted_incomplete_pressure_change(self):
        with self.assertRaises(InputError):
            validate_changes({'mass_flow_factor': 2}, 'Double the flow and change outlet pressure to 8.', validate_case(REFERENCE))

    def test_omitted_complete_pressure_change(self):
        with self.assertRaises(InputError):
            validate_changes({'mass_flow_factor': 2}, 'Double the flow and change outlet pressure to 8 bar absolute.', validate_case(REFERENCE))

    def test_omitted_temperature_change(self):
        with self.assertRaises(InputError):
            validate_changes({'mass_flow_factor': 2}, 'Double the flow and change temperature to 30 degC.', validate_case(REFERENCE))

    def test_preserved_pressure(self):
        validate_changes({'mass_flow_factor': 2}, 'Double the flow and keep the outlet pressure unchanged.', validate_case(REFERENCE))

    def test_omitted_incomplete_efficiency_change(self):
        with self.assertRaises(InputError):
            validate_changes({'mass_flow_factor': 2}, 'Double the flow and change the efficiency to 90.', validate_case(REFERENCE))

    def test_omitted_incomplete_temperature_change(self):
        with self.assertRaises(InputError):
            validate_changes({'mass_flow_factor': 2}, 'Double the flow and change the temperature to 50.', validate_case(REFERENCE))

    def test_omitted_incomplete_flow_change(self):
        with self.assertRaises(InputError):
            validate_changes({'efficiency': {'value': 90, 'unit': '%'}}, 'Change efficiency to 90% and change mass flow to 50.', validate_case(REFERENCE))

    def test_inlet_temperature_is_not_pressure(self):
        validate_changes({'mass_flow_factor': 2, 'temperature': {'value': 30, 'unit': 'degC'}}, 'Double the flow and change the inlet temperature to 30 degC.', validate_case(REFERENCE))

    def test_mixture(self):
        with self.assertRaises(InputError):
            validate_new_case(REFERENCE, BASE.replace('pure water', 'water and ethanol'))

if __name__ == '__main__':
    unittest.main(verbosity=2)
