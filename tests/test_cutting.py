"""Standalone tests: python -m unittest discover -s custom_addons/meb/tests -p test_cutting.py"""
import importlib.util
from pathlib import Path
import random
import unittest

spec = importlib.util.spec_from_file_location('cutting', Path(__file__).parents[1] / 'models/cutting.py')
cutting = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cutting)


class TestCutting(unittest.TestCase):
    def row(self, length, width, qty=1):
        return {'length_mm': length * 25.4, 'width_mm': width * 25.4, 'qty': qty}

    def test_exact_40_by_80_sheet_and_saw_loss(self):
        rows = [self.row(40, 20, 4)]
        plan = cutting.cutting_plan(rows, 2032, 1016, 0)
        self.assertEqual(plan['sheet_count'], 1)
        self.assertEqual(plan['utilization'], 100)
        self.assertEqual(cutting.cutting_plan(rows, 2032, 1016, 3)['sheet_count'], 2)

    def test_area_alone_is_not_a_cutting_plan(self):
        plan = cutting.cutting_plan([self.row(50, 25, 2)], 2032, 1016, 0)
        self.assertEqual(plan['sheet_count'], 2)
        self.assertEqual(plan['waste_pct'], 60.94)

    def test_rotation_and_oversized_panels(self):
        rows = [self.row(35, 70)]
        plan = cutting.cutting_plan(rows, 2032, 1016, 3, True)
        self.assertTrue(plan['sheets'][0]['pieces'][0]['rotated'])
        plan = cutting.cutting_plan(rows, 2032, 1016, 3, False)
        self.assertEqual(plan['sheet_count'], 0)
        self.assertEqual(plan['unplaced'][0]['qty'], 1)
        self.assertTrue(cutting.cutting_plan(rows, 0, 1016)['missing_dimensions'])
        self.assertTrue(cutting.cutting_plan([self.row(1, 1, 9999)], 2032, 1016)['too_large'])
        with self.assertRaises(ValueError):
            cutting.cutting_plan(rows, 2032, 1016, float('nan'))

    def test_every_piece_fits_with_no_overlap_and_kerf_clearance(self):
        rng = random.Random(24)
        rows = [self.row(rng.randint(5, 35), rng.randint(5, 70), rng.randint(1, 4)) for _ in range(25)]
        plan = cutting.cutting_plan(rows, 2032, 1016, 3)
        self.assertFalse(plan['unplaced'])
        self.assertEqual(sum(len(b['pieces']) for b in plan['sheets']), sum(r['qty'] for r in rows))
        for board in plan['sheets']:
            for i, p in enumerate(board['pieces']):
                self.assertGreaterEqual(p['x'], 0)
                self.assertGreaterEqual(p['y'], 0)
                self.assertLessEqual(p['x'] + p['length'], 2032.001)
                self.assertLessEqual(p['y'] + p['width'], 1016.001)
                for other in board['pieces'][i + 1:]:
                    self.assertTrue(p['x'] + p['length'] + 2.999 <= other['x'] or
                                    other['x'] + other['length'] + 2.999 <= p['x'] or
                                    p['y'] + p['width'] + 2.999 <= other['y'] or
                                    other['y'] + other['width'] + 2.999 <= p['y'])

    def test_full_sheets_and_duplicate_piece_orders(self):
        plan = cutting.cutting_plan([{'length_mm': 2440, 'width_mm': 1220, 'qty': 2000}], 2440, 1220)
        self.assertEqual(plan['sheet_count'], 2000)
        self.assertEqual(plan['utilization'], 100)
        self.assertTrue(all(len(board['pieces']) == 1 and not board['leftovers'] for board in plan['sheets']))
        rows = [{'length_mm': 600, 'width_mm': 300, 'qty': 3, 'label': 'First'},
                {'length_mm': 600, 'width_mm': 300, 'qty': 2, 'label': 'Second'}]
        plan = cutting.cutting_plan(rows, 2440, 1220)
        pieces = [piece for board in plan['sheets'] for piece in board['pieces']]
        self.assertEqual(sorted((piece['row'], piece['label']) for piece in pieces),
                         [(1, 'First')] * 3 + [(2, 'Second')] * 2)
        self.assertEqual(plan, cutting.cutting_plan(rows, 2440, 1220))
