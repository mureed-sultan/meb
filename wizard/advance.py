import math
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class Advance(models.TransientModel):
    _name = 'meb.advance'
    _description = 'Receive MEB Payment'
    _check_company_auto = True

    booking_id = fields.Many2one('meb.customer.booking.form', readonly=True, check_company=True)
    project_id = fields.Many2one('meb.project', readonly=True, check_company=True)
    order_booking_id = fields.Many2one(related='project_id.main_booking_id', string='Booking')
    company_id = fields.Many2one('res.company', compute='_compute_company', store=True, precompute=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    amount = fields.Monetary(required=True)
    balance = fields.Monetary(compute='_compute_balance', string='Outstanding Balance')
    paid_by_id = fields.Many2one('res.partner', string='Paid By', compute='_compute_paid_by', store=True, precompute=True,
                                readonly=False, required=True, check_company=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    journal_id = fields.Many2one('account.journal', required=True, check_company=True,
        domain="[('company_id', '=', company_id), ('type', 'in', ['bank', 'cash'])]")
    payment_method_line_id = fields.Many2one('account.payment.method.line', required=True,
        domain="[('journal_id', '=', journal_id), ('payment_type', '=', 'inbound')]", check_company=True)

    @api.model
    def default_get(self, field_names):
        vals = super().default_get(field_names)
        target = (self.env['meb.customer.booking.form'].browse(vals.get('booking_id'))
                  or self.env['meb.project'].browse(vals.get('project_id')))
        if target:
            if 'amount' in field_names:
                vals.setdefault('amount', target.amount_balance)
            cash = self.env['account.journal'].search([
                ('company_id', '=', target.company_id.id), ('type', '=', 'cash'),
                '|', ('currency_id', '=', False), ('currency_id', '=', target.currency_id.id)])
            cash = cash.filtered(lambda j: j.inbound_payment_method_line_ids.filtered('payment_account_id'))[:1]
            if cash and 'journal_id' in field_names and not vals.get('journal_id'):
                vals['journal_id'] = cash.id
                if 'payment_method_line_id' in field_names:
                    vals['payment_method_line_id'] = cash.inbound_payment_method_line_ids.filtered('payment_account_id')[:1].id
        return vals

    @api.depends('booking_id.company_id', 'project_id.company_id')
    def _compute_company(self):
        for rec in self:
            rec.company_id = (rec.booking_id or rec.project_id).company_id

    @api.depends('booking_id.amount_balance', 'project_id.amount_balance')
    def _compute_balance(self):
        for rec in self:
            rec.balance = (rec.booking_id or rec.project_id).amount_balance

    @api.constrains('booking_id', 'project_id')
    def _check_target(self):
        for rec in self:
            if bool(rec.booking_id) == bool(rec.project_id):
                raise UserError(_('Choose either a booking or a project for this receipt.'))

    @api.depends('booking_id.billing_partner_id', 'project_id.billing_partner_id')
    def _compute_paid_by(self):
        for rec in self:
            rec.paid_by_id = (rec.booking_id or rec.project_id).billing_partner_id

    @api.onchange('journal_id')
    def _onchange_journal(self):
        methods = self.journal_id.inbound_payment_method_line_ids
        self.payment_method_line_id = methods.filtered('payment_account_id')[:1] or methods[:1]

    def action_register(self):
        self.ensure_one()
        self._check_target()
        if self.project_id:
            project = self.project_id
            project._lock()
            if (not math.isfinite(self.amount) or self.currency_id.compare_amounts(self.amount, 0) <= 0
                    or self.currency_id.compare_amounts(self.amount, project.amount_balance) > 0):
                raise UserError(_('Enter a positive payment no greater than the project outstanding balance (%s).', project.amount_balance))
            remaining = self.currency_id.round(self.amount)
            jobs = project.booking_ids.filtered(lambda b: b.state in ('confirmed', 'ordered', 'invoiced'))
            for booking in jobs.sorted(lambda b: (b.order_date, b.id)):
                booking._lock()
                portion = min(remaining, booking.amount_balance)
                if not self.currency_id.is_zero(portion):
                    self.copy({'booking_id': booking.id, 'project_id': False, 'amount': portion,
                               'paid_by_id': self.paid_by_id.id}).action_register()
                    remaining = self.currency_id.round(remaining - portion)
                if self.currency_id.is_zero(remaining):
                    break
            if not self.currency_id.is_zero(remaining):
                raise UserError(_('The project balance changed. Reopen Receive Payment and try again.'))
            return (project.main_booking_id.action_open_order() if self.env.context.get('meb_order_payment')
                    else project.action_view_project())
        booking = self.booking_id
        booking._lock()
        if booking.state not in ('confirmed', 'ordered', 'invoiced'):
            raise UserError(_('Select an active confirmed booking.'))
        if (not math.isfinite(self.amount) or self.currency_id.compare_amounts(self.amount, 0) <= 0
                or self.currency_id.compare_amounts(self.amount, booking.amount_balance) > 0):
            raise UserError(_('Enter a positive payment no greater than the outstanding balance (%s).', booking.amount_balance))
        if self.journal_id.type not in ('bank', 'cash') or self.journal_id.company_id != booking.company_id:
            raise UserError(_('Choose a bank or cash journal belonging to the booking company.'))
        method = self.payment_method_line_id
        if method not in self.journal_id.inbound_payment_method_line_ids or not method.payment_account_id:
            raise UserError(_('Configure an inbound payment method with an outstanding receipts account.'))
        payment = self.env['account.payment'].with_company(booking.company_id).create({
            'meb_booking_id': booking.id, 'partner_id': booking.billing_partner_id.id, 'partner_type': 'customer',
            'meb_paid_by_id': self.paid_by_id.id,
            'payment_type': 'inbound', 'amount': self.amount, 'date': self.date, 'memo': booking.name,
            'currency_id': booking.currency_id.id, 'journal_id': self.journal_id.id,
            'payment_method_line_id': method.id, 'company_id': booking.company_id.id,
        })
        payment.action_post()
        if payment.move_id.state != 'posted':
            raise UserError(_('Advance did not produce a posted accounting entry. Check the journal configuration.'))
        booking.message_post(body=_('Payment received: %s', payment.display_name))
        return {'type': 'ir.actions.act_window', 'res_model': 'account.payment', 'res_id': payment.id, 'view_mode': 'form'}
