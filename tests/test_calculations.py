"""Run without Odoo: python -m unittest discover -s custom_addons/meb/tests -p test_calculations.py"""
import importlib.util
from pathlib import Path
import itertools
import unittest
spec = importlib.util.spec_from_file_location('meb_calc', Path(__file__).parents[1] / 'models' / 'meb_calc.py')
calc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(calc)
FIXTURE = [(79.87, 19.87, 6, 1196.88, 99.74), (31.12, 19.87, 6, 611.88, 50.99),
           (31.12, 18.87, 3, 299.94, 25.00), (23.62, 8.87, 3, 194.94, 16.25)]


class TestCalculations(unittest.TestCase):
    def test_legacy_fixture(self):
        rows = [calc.panel(calc.to_mm(l), calc.to_mm(w), q, [True] * 4) for l, w, q, _, _ in FIXTURE]
        for actual, (_, _, _, inches, feet) in zip(rows, FIXTURE):
            self.assertEqual((actual['edging_in'], actual['edging_ft']), (inches, feet))
        self.assertEqual(calc.rounded(sum(r['edging_in'] for r in rows)), 2303.64)
        self.assertEqual(calc.rounded(sum(r['edging_ft'] for r in rows)), 191.98)
        self.assertEqual(sum(r[2] for r in FIXTURE), 18)

    def test_round_trip_and_fractions(self):
        for value in (79.87, 0.5, 120):
            self.assertEqual(calc.from_mm(calc.to_mm(value)), value)
        self.assertEqual(calc.to_mm(2028.7, 'mm'), 2028.7)
        self.assertEqual(calc.to_mm(101.6, 'cm'), 1016)
        self.assertEqual(calc.from_mm(1016, 'cm'), 101.6)
        self.assertEqual(float(calc.parse_length('79 7/8')), 79.875)
        self.assertEqual(float(calc.parse_length('79-7/8')), 79.875)
        self.assertEqual(calc.rounded('24.995'), 25)
        self.assertEqual(calc.rounded('16.245'), 16.25)

    def test_every_edge_combination_and_allowance(self):
        for edges in itertools.product([False, True], repeat=4):
            result = calc.panel(254, 127, 3, list(edges), 2)
            expected = 3 * (254 * sum(edges[:2]) + 127 * sum(edges[2:]) + 2 * sum(edges))
            self.assertEqual(result['edging_mm'], expected)
        with self.assertRaises(ValueError): calc.panel(1, 1, 0, [True] * 4)
        with self.assertRaises(ValueError): calc.to_mm('NaN')
        with self.assertRaises(ValueError): calc.to_mm('Infinity')
        with self.assertRaises(ValueError): calc.to_mm('1/0')

    def test_sheet_and_billing_rounding(self):
        self.assertEqual(calc.sheets(2440 * 1220, 2440, 1220, 15), 2)
        self.assertEqual(calc.sheets(1, 0, 0, 15), 0)
        self.assertEqual(calc.billing_feet(191.98, '1'), 192)
        self.assertEqual(calc.billing_feet(191.98, '0.5'), 192)
        self.assertEqual(calc.billing_feet(191.1, '0.5'), 191.5)
