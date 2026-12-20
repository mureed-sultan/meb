import math
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from .meb_calc import from_mm, to_mm


class CuttingListType(models.Model):
    _name = 'meb.cutting.list.type'
    _description = 'MEB Cutting List Type'
    _order = 'sequence, name, id'
    _check_company_auto = True

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    meb_product_kind = fields.Selection([('sheet', 'Sheet'), ('edging', 'Edging'), ('charge', 'Extra Charge'), ('discount', 'Booking Discount')], index=True)
    meb_sheet_length_mm = fields.Float(digits=(12, 3), string='Sheet Length (mm)')
    meb_sheet_width_mm = fields.Float(digits=(12, 3), string='Sheet Width (mm)')
    meb_sheet_length_in = fields.Float(compute='_compute_sheet_units', inverse='_inverse_sheet_length_in', string='Sheet Length (inches)', digits=(12, 3))
    meb_sheet_width_in = fields.Float(compute='_compute_sheet_units', inverse='_inverse_sheet_width_in', string='Sheet Width (inches)', digits=(12, 3))
    meb_sheet_length_cm = fields.Float(compute='_compute_sheet_units', inverse='_inverse_sheet_length_cm', string='Sheet Length (cm)', digits=(12, 3))
    meb_sheet_width_cm = fields.Float(compute='_compute_sheet_units', inverse='_inverse_sheet_width_cm', string='Sheet Width (cm)', digits=(12, 3))
    meb_allow_rotation = fields.Boolean(default=True, string='Allow 90° Rotation', help='Disable for sheets whose grain direction must follow panel length.')
    meb_sheet_thickness_mm = fields.Float(digits=(12, 3), string='Sheet Thickness (mm)')
    # Retained for stored database compatibility; active sheet types are offered automatically.
    meb_portal_published = fields.Boolean(string='Published on MEB Portal')

    @api.depends('meb_sheet_length_mm', 'meb_sheet_width_mm')
    def _compute_sheet_units(self):
        for rec in self:
            for dimension in ('length', 'width'):
                for unit in ('in', 'cm'):
                    rec[f'meb_sheet_{dimension}_{unit}'] = from_mm(rec[f'meb_sheet_{dimension}_mm'], 'inch' if unit == 'in' else unit)

    @api.onchange('meb_sheet_length_in')
    def _inverse_sheet_length_in(self):
        for rec in self:
            if rec.meb_sheet_length_in != from_mm(rec.meb_sheet_length_mm):
                rec.meb_sheet_length_mm = to_mm(rec.meb_sheet_length_in)

    @api.onchange('meb_sheet_width_in')
    def _inverse_sheet_width_in(self):
        for rec in self:
            if rec.meb_sheet_width_in != from_mm(rec.meb_sheet_width_mm):
                rec.meb_sheet_width_mm = to_mm(rec.meb_sheet_width_in)

    @api.onchange('meb_sheet_length_cm')
    def _inverse_sheet_length_cm(self):
        for rec in self:
            if rec.meb_sheet_length_cm != from_mm(rec.meb_sheet_length_mm, 'cm'):
                rec.meb_sheet_length_mm = to_mm(rec.meb_sheet_length_cm, 'cm')

    @api.onchange('meb_sheet_width_cm')
    def _inverse_sheet_width_cm(self):
        for rec in self:
            if rec.meb_sheet_width_cm != from_mm(rec.meb_sheet_width_mm, 'cm'):
                rec.meb_sheet_width_mm = to_mm(rec.meb_sheet_width_cm, 'cm')

    @api.constrains('meb_sheet_length_mm', 'meb_sheet_width_mm', 'meb_sheet_thickness_mm', 'meb_product_kind', 'invoice_policy', 'list_price')
    def _check_meb_product(self):
        for rec in self:
            if any(not math.isfinite(v) or v < 0 for v in (rec.meb_sheet_length_mm, rec.meb_sheet_width_mm, rec.meb_sheet_thickness_mm)):
                raise ValidationError(_('Sheet dimensions must be finite and non-negative.'))
            if rec.meb_product_kind and rec.invoice_policy != 'order':
                raise ValidationError(_('MEB products must invoice ordered quantities.'))
            if rec.meb_product_kind in ('sheet', 'edging') and (not math.isfinite(rec.list_price) or rec.list_price < 0):
                raise ValidationError(_('Sheet and edging prices must be finite and non-negative.'))


class ProductProduct(models.Model):
    _inherit = 'product.product'

    # Sheet Types opens product variants. Delegation exposes template fields,
    # but does not inherit the template's onchange methods.
    @api.onchange('meb_sheet_length_in')
    def _onchange_meb_length_in(self):
        ProductTemplate._inverse_sheet_length_in(self)

    @api.onchange('meb_sheet_width_in')
    def _onchange_meb_width_in(self):
        ProductTemplate._inverse_sheet_width_in(self)

    @api.onchange('meb_sheet_length_cm')
    def _onchange_meb_length_cm(self):
        ProductTemplate._inverse_sheet_length_cm(self)

    @api.onchange('meb_sheet_width_cm')
    def _onchange_meb_width_cm(self):
        ProductTemplate._inverse_sheet_width_cm(self)
