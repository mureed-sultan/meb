"""A manager may change MEB company settings without gaining system administration."""
from odoo import api, fields, models, _
from odoo.exceptions import AccessError

SETTING_NAMES = [
    'meb_mm_precision', 'meb_inch_precision', 'meb_edging_round_ft', 'meb_edging_allowance_mm',
    'meb_sheet_waste_pct', 'meb_default_partner_id', 'meb_default_edging_product_id', 'meb_discount_product_id',
    'meb_auto_confirm_so', 'meb_portal_max_lines', 'meb_portal_max_upload_mb', 'meb_max_panel_mm',
    'meb_public_booking', 'meb_rate_limit', 'meb_review_user_id',
]


class MebSettings(models.TransientModel):
    _name = 'meb.settings'
    _description = 'MEB Company Settings'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    meb_mm_precision = fields.Integer(string='MM Display Decimals')
    meb_inch_precision = fields.Integer(string='Inch Display Decimals')
    meb_edging_round_ft = fields.Selection([('none','None'),('1','Whole Foot'),('0.5','Half Foot')], required=True, string='Billing Rounding')
    meb_edging_allowance_mm = fields.Float(string='Trim Allowance (mm)')
    meb_sheet_waste_pct = fields.Float(string='Waste %')
    meb_default_partner_id = fields.Many2one('res.partner', check_company=True, string='Walk-in Customer')
    meb_default_edging_product_id = fields.Many2one('product.product', check_company=True, domain="[('meb_product_kind','=','edging')]", string='Portal Edging')
    meb_discount_product_id = fields.Many2one('product.product', check_company=True, domain="[('meb_product_kind','=','discount')]", string='Discount Product')
    meb_auto_confirm_so = fields.Boolean(string='Auto Confirm Sales Orders')
    meb_portal_max_lines = fields.Integer(string='Maximum Rows')
    meb_portal_max_upload_mb = fields.Integer(string='File Limit (MB)')
    meb_max_panel_mm = fields.Float(string='Maximum Panel Side (mm)')
    meb_public_booking = fields.Boolean(string='Public Booking Enabled')
    meb_rate_limit = fields.Integer(string='Attempts per IP per Hour')
    meb_review_user_id = fields.Many2one('res.users', check_company=True, string='Booking Reviewer')

    @api.model
    def default_get(self, field_names):
        vals = super().default_get(field_names)
        company = self.env.company
        for name in SETTING_NAMES:
            if name in field_names:
                value = company[name]
                vals[name] = value.id if company._fields[name].type == 'many2one' else value
        return vals

    @api.onchange('company_id')
    def _onchange_company(self):
        if self.company_id in self.env.companies:
            for name in SETTING_NAMES:
                self[name] = self.company_id[name]

    def action_save(self):
        self.ensure_one()
        self.check_access('write')
        if not self.env.user.has_group('meb.group_meb_manager') or self.company_id not in self.env.companies:
            raise AccessError(_('Only an MEB manager may configure an allowed company.'))
        vals = {name: self[name].id if self._fields[name].type == 'many2one' else self[name] for name in SETTING_NAMES}
        self.company_id.sudo().write(vals)
        return {'type': 'ir.actions.act_window_close'}
