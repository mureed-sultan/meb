"""Standalone: python -m unittest discover -s custom_addons/meb/tests -p test_cutting_diagram.py"""
import base64
import importlib.util
from pathlib import Path
import unittest
from xml.etree import ElementTree as ET

spec = importlib.util.spec_from_file_location('cutting_diagram', Path(__file__).parents[1] / 'models/cutting_diagram.py')
diagram = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diagram)


class TestCuttingDiagram(unittest.TestCase):
    def test_mm_labels_rotated_edging_and_safe_names(self):
        piece = {'number': '1.2', 'label': '<script>bad</script>', 'length': 300.125, 'width': 600,
                 'rotated': True, 'edges': [True, False, True, False], 'x': 0, 'y': 0, 'row': 1,
                 'clearances': {'left': 0, 'right': 2139.875, 'top': 0, 'bottom': 620}}
        self.assertEqual(diagram.edge_sides(piece), [('W1', True), ('L1', True), ('W2', False), ('L2', False)])
        svg = ET.fromstring(base64.b64decode(diagram.piece_diagram(piece).split(',', 1)[1]))
        text = ' '.join(svg.itertext())
        self.assertIn('PIECE #1.2', text)
        self.assertIn('W1  300.125 mm  EDGE', text)
        self.assertIn('L1 EDGE', text)
        self.assertIn('600 mm', text)
        self.assertIn('RIGHT 2139.875 mm', text)
        self.assertIn('BOTTOM 620 mm', text)
        self.assertFalse(svg.findall('.//{http://www.w3.org/2000/svg}script'))
        self.assertEqual(len(svg.findall('.//{http://www.w3.org/2000/svg}line')), 2)
        plan = {'length_mm': 2440, 'width_mm': 1220}
        board = {'pieces': [piece], 'leftovers': []}
        board['sections'] = diagram.sheet_sections(plan, board)
        overview = ET.fromstring(base64.b64decode(diagram.sheet_diagram(plan, board).split(',', 1)[1]))
        self.assertIn('2440 mm', ' '.join(overview.itertext()))
        self.assertIn('#1.2', ' '.join(overview.itertext()))

    def test_four_side_sections_include_exact_saw_gaps_and_offcuts(self):
        plan = {'length_mm': 1000, 'width_mm': 600}
        board = {'pieces': [
            {'x': 0, 'y': 0, 'length': 600, 'width': 300, 'number': '1.1'},
            {'x': 603, 'y': 0, 'length': 397, 'width': 300, 'number': '2.1'}],
            'leftovers': [{'x': 0, 'y': 303, 'length': 1000, 'width': 297}]}
        sections = diagram.sheet_sections(plan, board)
        self.assertEqual(sections[0]['segments'], [
            {'label': '#1.1', 'start_mm': 0, 'length_mm': 600},
            {'label': 'Saw', 'start_mm': 600, 'length_mm': 3},
            {'label': '#2.1', 'start_mm': 603, 'length_mm': 397}])
        self.assertEqual(sections[1]['segments'], [{'label': 'Offcut 1', 'start_mm': 0, 'length_mm': 1000}])
        for section in sections:
            total = 1000 if section['side'] in ('TOP', 'BOTTOM') else 600
            cursor = 0
            for segment in section['segments']:
                self.assertEqual(segment['start_mm'], cursor)
                cursor += segment['length_mm']
            self.assertEqual(cursor, total)
        self.assertEqual([s['length_mm'] for s in sections[2]['segments']], [300, 3, 297])
        self.assertEqual([s['length_mm'] for s in sections[3]['segments']], [300, 3, 297])

    def test_unrotated_sides_follow_length_and_width(self):
        self.assertEqual(diagram.edge_sides({'edges': [True, False, False, True]}),
                         [('L1', True), ('W2', True), ('L2', False), ('W1', False)])

    def test_narrow_sheet_keeps_all_four_overall_dimensions(self):
        plan = {'length_mm': 100, 'width_mm': 5000}
        board = {'pieces': [], 'leftovers': [{'x': 0, 'y': 0, 'length': 100, 'width': 5000}]}
        board['sections'] = diagram.sheet_sections(plan, board)
        svg = ET.fromstring(base64.b64decode(diagram.sheet_diagram(plan, board).split(',', 1)[1]))
        text = ' '.join(svg.itertext())
        for side, size in [('TOP', 100), ('BOTTOM', 100), ('LEFT', 5000), ('RIGHT', 5000)]:
            self.assertIn(f'{side} - {size} mm', text)
