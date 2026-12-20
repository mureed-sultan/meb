"""Deterministic guillotine cutting plans, using integer thousandths of a mm.

Try several piece orders and both cut directions. This is a practical packing
heuristic, not a proof of the global optimum. Every returned layout is feasible.
"""
import math


def cutting_plan(rows, length_mm, width_mm, kerf_mm=5, allow_rotation=True):
    def units(value):
        if not math.isfinite(value) or value < 0:
            raise ValueError('Cutting dimensions must be finite and non-negative.')
        return round(value * 1000)

    length, width, kerf = map(units, (length_mm, width_mm, kerf_mm))
    result = {'length_mm': length_mm, 'width_mm': width_mm, 'sheets': [],
              'sheet_count': 0, 'utilization': 0, 'waste_pct': 0,
              'unplaced': [], 'missing_dimensions': not (length and width), 'too_large': False}
    if not length or not width:
        return result
    if sum(row['qty'] for row in rows) > 2000:
        result['too_large'] = True
        return result
    pieces = []
    for index, row in enumerate(rows, 1):
        a, b = units(row['length_mm']), units(row['width_mm'])
        if not a or not b or row['qty'] <= 0:
            continue  # An unfinished inline entry has no physical area yet.
        if not ((a <= length and b <= width) or (allow_rotation and b <= length and a <= width)):
            result['unplaced'].append({'label': row.get('label') or str(index), 'qty': row['qty']})
            continue
        for _ in range(row['qty']):
            pieces.append((a, b, row.get('label') or str(index), index))

    def pack(order, split):
        boards = []
        available = {}
        for a, b, label, row in order:
            best = None
            for bi, board in available.items():
                for fi, (x, y, fl, fw) in enumerate(board['free']):
                    for pl, pw, rotated in ((a, b, False), (b, a, True)) if allow_rotation and a != b else ((a, b, False),):
                        if pl <= fl and pw <= fw:
                            score = (fl * fw - pl * pw, min(fl - pl, fw - pw), bi, fi, rotated)
                            if best is None or score < best[0]:
                                best = (score, bi, fi, pl, pw, rotated)
            if best is None:
                boards.append({'free': [(0, 0, length, width)], 'pieces': []})
                pl, pw, rotated = (a, b, False) if a <= length and b <= width else (b, a, True)
                bi, fi = len(boards) - 1, 0
                available[bi] = boards[bi]
            else:
                _, bi, fi, pl, pw, rotated = best
            board = boards[bi]
            x, y, fl, fw = board['free'].pop(fi)
            dl, dw = max(fl - pl - kerf, 0), max(fw - pw - kerf, 0)
            # Both alternatives are two full guillotine cuts through this free rectangle.
            if split == 'length':
                leftovers = [(x + pl + kerf, y, dl, fw), (x, y + pw + kerf, pl, dw)]
            else:
                leftovers = [(x + pl + kerf, y, dl, pw), (x, y + pw + kerf, fl, dw)]
            board['free'].extend(r for r in leftovers if r[2] > 0 and r[3] > 0)
            if not board['free']:
                del available[bi]
            board['pieces'].append({'x': x / 1000, 'y': y / 1000, 'length': pl / 1000,
                                    'width': pw / 1000, 'label': label, 'row': row, 'rotated': rotated})
        return boards

    orders = [lambda p: p[0] * p[1], lambda p: max(p[:2]), lambda p: p[0], lambda p: p[1]]
    seen = set()
    candidates = []
    for key in orders:
        order = sorted(pieces, key=key, reverse=True)
        signature = tuple(piece[3] for piece in order)
        if signature not in seen:
            seen.add(signature)
            candidates.extend(pack(order, split) for split in ('length', 'width'))
    boards = min(candidates, key=lambda bs: (len(bs), -sum(l * l * w * w for b in bs for _, _, l, w in b['free'])))
    for board in boards:
        board['leftovers'] = [{'x': x / 1000, 'y': y / 1000, 'length': l / 1000, 'width': w / 1000}
                              for x, y, l, w in board.pop('free')]
        area = sum(p['length'] * p['width'] for p in board['pieces'])
        board['utilization'] = round(100 * area / (length_mm * width_mm), 2)
    area = sum(a * b for a, b, _, _ in pieces)
    result.update(sheets=boards, sheet_count=len(boards),
                  utilization=round(100 * area / (len(boards) * length * width), 2) if boards else 0)
    result['waste_pct'] = round(100 - result['utilization'], 2) if boards else 0
    return result
