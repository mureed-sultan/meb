"""Shared millimetre drawings for the booking screen and workshop PDF."""
import base64
from xml.etree import ElementTree as ET


def dimension(value):
    return f'{value:.3f}'.rstrip('0').rstrip('.')


def _node(parent, tag, **attributes):
    return ET.SubElement(parent, tag, {key.replace('_', '-'): str(value) for key, value in attributes.items()})


def _text(parent, x, y, text, size=18, **attributes):
    node = _node(parent, 'text', x=x, y=y, font_size=size, **{'text_anchor': 'middle', **attributes})
    node.text = str(text)


def _image(svg):
    return 'data:image/svg+xml;base64,' + base64.b64encode(ET.tostring(svg, encoding='utf-8')).decode()


def _svg(width, height):
    return ET.Element('svg', xmlns='http://www.w3.org/2000/svg', viewBox=f'0 0 {width} {height}',
                      width=str(width), height=str(height), attrib={'font-family': 'DejaVu Sans, Arial, sans-serif'})


def edge_sides(piece):
    l1, l2, w1, w2 = piece.get('edges', [False] * 4)
    if piece.get('rotated'):
        return [('W1', w1), ('L1', l1), ('W2', w2), ('L2', l2)]
    return [('L1', l1), ('W2', w2), ('L2', l2), ('W1', w1)]


def _edging(svg, piece, x, y, width, height, inset, stroke):
    sides = [(x + inset, y + inset, x + width - inset, y + inset),
             (x + width - inset, y + inset, x + width - inset, y + height - inset),
             (x + inset, y + height - inset, x + width - inset, y + height - inset),
             (x + inset, y + inset, x + inset, y + height - inset)]
    for (_, selected), (x1, y1, x2, y2) in zip(edge_sides(piece), sides):
        if selected:
            _node(svg, 'line', x1=x1, y1=y1, x2=x2, y2=y2, stroke='#111827', stroke_width=stroke)


def sheet_sections(plan, board):
    rectangles = [(piece, '#' + piece['number']) for piece in board['pieces']]
    rectangles += [(offcut, 'Offcut ' + str(index)) for index, offcut in enumerate(board['leftovers'], 1)]
    sections = []
    for side, axis, size, cross, depth, far in (
            ('TOP', 'x', 'length', 'y', 'width', False),
            ('BOTTOM', 'x', 'length', 'y', 'width', True),
            ('LEFT', 'y', 'width', 'x', 'length', False),
            ('RIGHT', 'y', 'width', 'x', 'length', True)):
        limit = round(plan[size + '_mm'] * 1000)
        border = round(plan[depth + '_mm'] * 1000) if far else 0
        intervals = sorted((round(rect[axis] * 1000), round((rect[axis] + rect[size]) * 1000), label)
            for rect, label in rectangles
            if round((rect[cross] + (rect[depth] if far else 0)) * 1000) == border)
        segments, cursor = [], 0
        for start, end, label in intervals + [(limit, limit, '')]:
            if start > cursor:
                segments.append({'label': 'Saw', 'start_mm': cursor / 1000, 'length_mm': (start - cursor) / 1000})
            if end > start:
                segments.append({'label': label, 'start_mm': start / 1000, 'length_mm': (end - start) / 1000})
            cursor = end
        sections.append({'side': side, 'segments': segments})
    return sections


def _dimension_line(svg, x, y, span, label, vertical=False):
    group = _node(svg, 'g', transform=f'translate({x} {y}) rotate({90 if vertical else 0})')
    _node(group, 'line', x1=0, y1=0, x2=span, y2=0, stroke='#334155', stroke_width=1)
    for end in (0, span):
        _node(group, 'line', x1=end, y1=-6, x2=end, y2=6, stroke='#334155', stroke_width=1)
    if label:
        _text(group, span / 2, -12, label, 18)


def sheet_diagram(plan, board):
    scale = min(1000 / plan['length_mm'], 650 / plan['width_mm'])
    width, height = plan['length_mm'] * scale, plan['width_mm'] * scale
    svg = _svg(1400, height + 390)
    x, y = (1400 - width) / 2, 170
    pattern = _node(_node(svg, 'defs'), 'pattern', id='offcut', width=12, height=12, patternUnits='userSpaceOnUse')
    _node(pattern, 'rect', width=12, height=12, fill='#f1f5f9')
    _node(pattern, 'path', d='M0,12 L12,0', stroke='#cbd5e1', stroke_width=1)
    _node(svg, 'rect', x=x, y=y, width=width, height=height, fill='#ffe4e6', stroke='#111827', stroke_width=2)
    for section in board['sections']:
        side = section['side']
        vertical = side in ('LEFT', 'RIGHT')
        dx, dy = (x - 48 if side == 'LEFT' else x + width + 48, y) if vertical else (x, y - 48 if side == 'TOP' else y + height + 48)
        for segment in section['segments']:
            start, span = segment['start_mm'] * scale, segment['length_mm'] * scale
            label = dimension(segment['length_mm']) + ' mm'
            _dimension_line(svg, dx if vertical else dx + start, dy + start if vertical else dy, span,
                            label if span >= len(label) * 10 else '', vertical)
        dx, dy = (x - 120 if side == 'LEFT' else x + width + 120, y) if vertical else (x, y - 115 if side == 'TOP' else y + height + 115)
        _dimension_line(svg, dx, dy, height if vertical else width,
                        side + ' - ' + dimension(plan['width_mm' if vertical else 'length_mm']) + ' mm', vertical)
    for index, offcut in enumerate(board['leftovers'], 1):
        ox, oy = x + offcut['x'] * scale, y + offcut['y'] * scale
        ow, oh = offcut['length'] * scale, offcut['width'] * scale
        _node(svg, 'rect', x=ox, y=oy, width=ow, height=oh, fill='url(#offcut)', stroke='#94a3b8', stroke_width=1)
        if ow > 150 and oh > 55:
            _text(svg, ox + ow / 2, oy + oh / 2 - 4, 'Offcut ' + str(index), 18)
            _text(svg, ox + ow / 2, oy + oh / 2 + 20,
                  dimension(offcut['length']) + ' x ' + dimension(offcut['width']) + ' mm', 16)
    colors = ['#dbeafe', '#dcfce7', '#fef3c7', '#fce7f3', '#ede9fe', '#cffafe']
    for piece in board['pieces']:
        px, py = x + piece['x'] * scale, y + piece['y'] * scale
        pw, ph = piece['length'] * scale, piece['width'] * scale
        _node(svg, 'rect', x=px, y=py, width=pw, height=ph, fill=colors[(piece['row'] - 1) % len(colors)],
              stroke='#64748b', stroke_width=1)
        _edging(svg, piece, px, py, pw, ph, min(3, pw / 8, ph / 8), 2)
        number = '#' + piece['number']
        if pw > 40 and ph > 22:
            _text(svg, px + pw / 2, py + ph / 2, number, min(22, ph / 3, (pw - 8) / (len(number) * .7)), font_weight='bold')
        if pw > 125 and ph > 70:
            for ty in (py + 20, py + ph - 10):
                _text(svg, px + pw / 2, ty, dimension(piece['length']) + ' mm', 16)
            for tx in (px + 20, px + pw - 10):
                _text(svg, tx, py + ph / 2, dimension(piece['width']) + ' mm', 16,
                      transform=f'rotate(-90 {tx} {py + ph / 2})')
    _text(svg, 700, height + 330, 'Hatched = offcut. Pink gaps = saw loss. Double line = EDGING.', 20)
    _text(svg, 700, height + 360, 'Small sections: see the exact side breakdown below.', 18)
    return _image(svg)


def piece_diagram(piece):
    svg = _svg(620, 570)
    _text(svg, 310, 30, 'PIECE #' + piece['number'], 30, font_weight='bold')
    _text(svg, 310, 57, piece.get('label', '')[:36], 18)
    x, y, width, height = (220, 120, 180, 280) if piece.get('rotated') else (150, 140, 320, 220)
    _node(svg, 'rect', x=x, y=y, width=width, height=height, fill='#f8fafc', stroke='#64748b', stroke_width=2)
    _edging(svg, piece, x, y, width, height, 6, 4)
    for index, (code, selected) in enumerate(edge_sides(piece)):
        mm = piece['length'] if index % 2 == 0 else piece['width']
        attrs = {'font_weight': 'bold' if selected else 'normal'}
        if index in (0, 2):
            label = f'{code}  {dimension(mm)} mm' + ('  EDGE' if selected else '')
            _text(svg, x + width / 2, y - 26 if index == 0 else y + height + 36, label, 24, **attrs)
        else:
            tx = x + width + 10 if index == 1 else x - 10
            anchor = 'start' if index == 1 else 'end'
            _text(svg, tx, y + height / 2 - 7, code + (' EDGE' if selected else ''), 24, text_anchor=anchor, **attrs)
            _text(svg, tx, y + height / 2 + 23, dimension(mm) + ' mm', 22, text_anchor=anchor, **attrs)
    _text(svg, 310, y + height / 2 - 7, dimension(piece['length']) + ' mm', 28, font_weight='bold')
    _text(svg, 310, y + height / 2 + 30, 'x ' + dimension(piece['width']) + ' mm', 28, font_weight='bold')
    clearances = piece['clearances']
    _text(svg, 310, 478, 'DISTANCE FROM PIECE TO SHEET EDGES', 18, font_weight='bold')
    _text(svg, 310, 504, f"LEFT {dimension(clearances['left'])} mm     RIGHT {dimension(clearances['right'])} mm", 20)
    _text(svg, 310, 532, f"TOP {dimension(clearances['top'])} mm     BOTTOM {dimension(clearances['bottom'])} mm", 20)
    _text(svg, 310, 558, 'Double line = EDGING. Detail picture is not to scale.', 14)
    return _image(svg)
