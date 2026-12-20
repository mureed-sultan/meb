from datetime import date
from odoo import fields, models, _
from odoo.exceptions import AccessError, ValidationError


class CustomerLedgerWizard(models.TransientModel):
    _name = 'meb.customer.ledger'
    _description = 'Print MEB Customer Ledger'
    _check_company_auto = True

    partner_id = fields.Many2one('res.partner', string='Customer / Billed Account', required=True, check_company=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    basis = fields.Selection([('bookings', 'MEB Bookings / Credit History'),
        ('posted', 'Posted Accounting Entries')], default='bookings', required=True, string='Ledger Type')
    date_from = fields.Date(required=True, default=lambda s: date(fields.Date.context_today(s).year, 1, 1))
    date_to = fields.Date(required=True, default=fields.Date.context_today)

    def action_print(self):
        self.ensure_one()
        if self.company_id not in self.env.companies:
            raise AccessError(_('Choose an active company.'))
        if self.date_from > self.date_to:
            raise ValidationError(_('From date must not be after To date.'))
        return self.env.ref('meb.report_customer_ledger').report_action(self.partner_id, config=False, data={
            'partner_ids': self.partner_id.ids, 'company_id': self.company_id.id,
            'date_from': str(self.date_from), 'date_to': str(self.date_to), 'basis': self.basis})
