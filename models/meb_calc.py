"""Canonical millimetres, Decimal HALF-UP and per-line rounded header totals."""
from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING
import re

INCH = Decimal('25.4')


def decimal(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError('A finite number is required.')
    return result


def rounded(value, digits=2):
    return float(decimal(value).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def parse_length(value):
    value = str(value).strip()
    match = re.fullmatch(r'(?:(\d+)[ -])?(\d+)/(\d+)', value)
    if match:
        whole, num, den = match.groups()
        if not int(den):
            raise ValueError('Fraction denominator cannot be zero.')
        return decimal(whole or 0) + decimal(num) / decimal(den)
    return decimal(value)


def to_mm(value, unit='inch'):
    if unit not in ('inch', 'cm', 'mm'):
        raise ValueError('Choose inches, centimetres or millimetres.')
    return rounded(parse_length(value) * {'inch': INCH, 'cm': 10, 'mm': 1}[unit], 3)


def from_mm(value, unit='inch'):
    if unit not in ('inch', 'cm', 'mm'):
        raise ValueError('Choose inches, centimetres or millimetres.')
    return rounded(decimal(value) / {'inch': INCH, 'cm': 10, 'mm': 1}[unit], 3)


inch_to_mm = to_mm
mm_to_inch = from_mm


def panel(length_mm, width_mm, qty, edges, allowance_mm=0):
    length, width, qty, allowance = map(decimal, (length_mm, width_mm, qty, allowance_mm))
    if length <= 0 or width <= 0 or qty <= 0 or qty != qty.to_integral_value() or allowance < 0:
        raise ValueError('Dimensions and whole quantities must be positive; trim cannot be negative.')
    if len(edges) != 4 or any(type(v) is not bool for v in edges):
        raise ValueError('Four Boolean edge selections are required.')
    nl, nw = sum(edges[:2]), sum(edges[2:])
    mm = qty * (length * nl + width * nw + allowance * (nl + nw))
    area = length * width * qty
    return {'edging_mm': rounded(mm, 3), 'edging_in': rounded(mm / INCH),
            'edging_ft': rounded(mm / INCH / 12), 'area_mm2': float(area),
            'area_sqft': float(area / (INCH * 12) ** 2), 'edge_count': nl + nw}


def sheets(area_mm2, length_mm, width_mm, waste):
    area, length, width, waste = map(decimal, (area_mm2, length_mm, width_mm, waste))
    if not 0 <= waste <= 100 or area < 0:
        raise ValueError('Invalid panel area or waste percentage.')
    if length <= 0 or width <= 0:
        return 0
    return int((area * (1 + waste / 100) / (length * width)).to_integral_value(rounding=ROUND_CEILING))


def billing_feet(feet, step='none'):
    if step == 'none':
        return rounded(feet)
    step = decimal(step)
    return float((decimal(feet) / step).to_integral_value(rounding=ROUND_CEILING) * step)
