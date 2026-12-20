import math
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class Company(models.Model):
    _inherit = 'res.company'

    meb_mm_precision = fields.Integer(default=1, string='Millimetre Display Decimals')
    meb_inch_precision = fields.Integer(default=2, string='Inch Display Decimals')
    meb_edging_round_ft = fields.Selection([('none', 'No rounding'), ('1', 'Round up to one foot'), ('0.5', 'Round up to half foot')], default='none', required=True)
    meb_edging_allowance_mm = fields.Float(default=0, digits=(12, 3), string='Trim per Banded Edge (mm)')
    meb_sheet_waste_pct = fields.Float(default=15, string='Sheet Waste %')
    meb_default_partner_id = fields.Many2one('res.partner', check_company=True, string='Default Walk-in Customer')
    meb_default_edging_product_id = fields.Many2one('product.product', check_company=True, domain="[('meb_product_kind', '=', 'edging')]", string='Default Portal Edging')
    meb_discount_product_id = fields.Many2one('product.product', check_company=True, domain="[('meb_product_kind', '=', 'discount')]", string='Booking Discount Product')
    meb_auto_confirm_so = fields.Boolean(string='Automatically Confirm MEB Sales Orders')
    meb_portal_max_lines = fields.Integer(default=200, string='Maximum Portal Rows')
    meb_portal_max_upload_mb = fields.Integer(default=10, string='Upload Limit per File (MB)')
    meb_max_panel_mm = fields.Float(default=5000, string='Maximum Panel Side (mm)')
    meb_public_booking = fields.Boolean(default=True, string='Public MEB Booking')
    # Retained for existing company settings; online MEB booking no longer uses CAPTCHA.
    meb_require_captcha = fields.Boolean(default=True, string='Require Configured reCAPTCHA')
    meb_rate_limit = fields.Integer(default=10, string='Submissions per IP per Hour')
    meb_review_user_id = fields.Many2one('res.users', string='New Booking Reviewer', check_company=True)

    @api.constrains('meb_sheet_waste_pct', 'meb_rate_limit', 'meb_max_panel_mm', 'meb_portal_max_lines', 'meb_portal_max_upload_mb', 'meb_edging_allowance_mm', 'meb_mm_precision', 'meb_inch_precision')
    def _check_meb_settings(self):
        for rec in self:
            if not 0 <= rec.meb_sheet_waste_pct <= 100 or not 1 <= rec.meb_rate_limit <= 100:
                raise ValidationError(_('Waste must be 0–100% and rate limit 1–100.'))
            if not 1 <= rec.meb_portal_max_lines <= 1000 or not 1 <= rec.meb_portal_max_upload_mb <= 20:
                raise ValidationError(_('Allow 1–1000 rows and 1–20 MB per file.'))
            if any(not math.isfinite(v) or v < 0 for v in (rec.meb_max_panel_mm, rec.meb_edging_allowance_mm)) or not rec.meb_max_panel_mm:
                raise ValidationError(_('Panel limit must be positive and trim allowance non-negative.'))
            if not 0 <= rec.meb_mm_precision <= 3 or not 0 <= rec.meb_inch_precision <= 3:
                raise ValidationError(_('Display precision must be between 0 and 3.'))


class Settings(models.TransientModel):
    _inherit = 'res.config.settings'

    meb_mm_precision = fields.Integer(related='company_id.meb_mm_precision', readonly=False)
    meb_inch_precision = fields.Integer(related='company_id.meb_inch_precision', readonly=False)
    meb_edging_round_ft = fields.Selection(related='company_id.meb_edging_round_ft', readonly=False)
    meb_edging_allowance_mm = fields.Float(related='company_id.meb_edging_allowance_mm', readonly=False)
    meb_sheet_waste_pct = fields.Float(related='company_id.meb_sheet_waste_pct', readonly=False)
    meb_default_partner_id = fields.Many2one(related='company_id.meb_default_partner_id', readonly=False)
    meb_default_edging_product_id = fields.Many2one(related='company_id.meb_default_edging_product_id', readonly=False)
    meb_discount_product_id = fields.Many2one(related='company_id.meb_discount_product_id', readonly=False)
    meb_auto_confirm_so = fields.Boolean(related='company_id.meb_auto_confirm_so', readonly=False)
    meb_portal_max_lines = fields.Integer(related='company_id.meb_portal_max_lines', readonly=False)
    meb_portal_max_upload_mb = fields.Integer(related='company_id.meb_portal_max_upload_mb', readonly=False)
    meb_max_panel_mm = fields.Float(related='company_id.meb_max_panel_mm', readonly=False)
    meb_public_booking = fields.Boolean(related='company_id.meb_public_booking', readonly=False)
    meb_rate_limit = fields.Integer(related='company_id.meb_rate_limit', readonly=False)
    meb_review_user_id = fields.Many2one(related='company_id.meb_review_user_id', readonly=False)
