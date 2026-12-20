from odoo import api, fields, models, _, Command
from odoo.exceptions import AccessError


def normalize_phone(value):
    return (value or '').strip().casefold() or False


class Partner(models.Model):
    _inherit = 'res.partner'

    meb_phone = fields.Char(compute='_compute_meb_phone', store=True, index=True)
    meb_booking_count = fields.Integer(compute='_compute_meb_booking_count', groups='meb.group_meb_user')
    meb_is_carpenter = fields.Boolean(compute='_compute_meb_is_carpenter', compute_sudo=True)
    meb_customer_booking_ids = fields.One2many('meb.customer.booking.form', 'partner_id', groups='meb.group_meb_user')
    meb_carpenter_booking_ids = fields.One2many('meb.customer.booking.form', 'carpenter_id', groups='meb.group_meb_user')
    meb_customer_order_ids = fields.One2many('meb.customer.booking.form', 'partner_id', domain=[('is_job', '=', False)], groups='meb.group_meb_user')
    meb_carpenter_order_ids = fields.One2many('meb.customer.booking.form', 'carpenter_id', domain=[('is_job', '=', False)], groups='meb.group_meb_user')
    meb_billed_order_ids = fields.One2many('meb.customer.booking.form', 'billing_partner_id', domain=[('is_job', '=', False)], groups='meb.group_meb_user')
    meb_pending_billed_order_ids = fields.Many2many('meb.customer.booking.form', compute='_compute_meb_pending_billed_orders',
        string='Pending Payment Bookings', groups='meb.group_meb_user')
    meb_customer_project_ids = fields.One2many('meb.project', 'partner_id', groups='meb.group_meb_user')
    meb_carpenter_project_ids = fields.One2many('meb.project', 'carpenter_id', groups='meb.group_meb_user')
    meb_billed_booking_ids = fields.One2many('meb.customer.booking.form', 'billing_partner_id', groups='meb.group_meb_user')
    meb_payment_ids = fields.One2many('account.payment', 'partner_id',
        domain=[('meb_booking_id', '!=', False)], groups='account.group_account_invoice,account.group_account_readonly')
    meb_currency_id = fields.Many2one('res.currency', compute='_compute_meb_balance', groups='meb.group_meb_user')
    meb_billed_total = fields.Monetary(compute='_compute_meb_balance', currency_field='meb_currency_id', string='Total Billed', groups='meb.group_meb_user')
    meb_settled_total = fields.Monetary(compute='_compute_meb_balance', currency_field='meb_currency_id', string='Paid / Settled', groups='meb.group_meb_user')
    meb_balance = fields.Monetary(compute='_compute_meb_balance', currency_field='meb_currency_id', string='Amount Owed', groups='meb.group_meb_user')
    meb_order_carpenter_ids = fields.Many2many('res.partner', compute='_compute_meb_order_contacts',
        string='Carpenters', groups='meb.group_meb_user')
    meb_order_customer_ids = fields.Many2many('res.partner', compute='_compute_meb_order_contacts',
        string='Customers', groups='meb.group_meb_user')

    @api.depends('meb_customer_booking_ids.carpenter_id', 'meb_carpenter_booking_ids.partner_id')
    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_meb_order_contacts(self):
        for rec in self:
            rec.meb_order_carpenter_ids = rec.meb_customer_booking_ids.carpenter_id
            rec.meb_order_customer_ids = rec.meb_carpenter_booking_ids.partner_id

    @api.depends('meb_billed_order_ids.order_balance', 'meb_billed_order_ids.state', 'meb_billed_order_ids.company_id')
    @api.depends_context('company', 'allowed_company_ids')
    def _compute_meb_pending_billed_orders(self):
        for rec in self:
            rec.meb_pending_billed_order_ids = rec.meb_billed_order_ids.filtered(
                lambda booking: booking.company_id == self.env.company
                and booking.state not in ('draft', 'cancel')
                and not booking.currency_id.is_zero(booking.order_balance))

    @api.depends('meb_billed_booking_ids.dashboard_due', 'meb_billed_booking_ids.dashboard_received',
                 'meb_billed_booking_ids.dashboard_balance', 'meb_billed_booking_ids.state', 'meb_billed_booking_ids.company_id')
    @api.depends_context('company', 'uid', 'allowed_company_ids')
    def _compute_meb_balance(self):
        for rec in self:
            jobs = rec.meb_billed_booking_ids.filtered(
                lambda b: b.company_id == self.env.company and b.state not in ('draft', 'cancel'))
            rec.meb_currency_id = self.env.company.currency_id
            rec.meb_billed_total = sum(jobs.mapped('dashboard_due'))
            rec.meb_settled_total = sum(jobs.mapped('dashboard_received'))
            rec.meb_balance = sum(jobs.mapped('dashboard_balance'))

    @api.depends('phone', 'country_id.code', 'company_id')
    def _compute_meb_phone(self):
        for rec in self:
            rec.meb_phone = normalize_phone(rec.phone)

    @api.depends('category_id', 'meb_carpenter_booking_ids', 'meb_carpenter_project_ids')
    def _compute_meb_is_carpenter(self):
        tag = self.env.ref('meb.partner_tag_carpenter')
        for rec in self:
            rec.meb_is_carpenter = (tag in rec.category_id or bool(rec.meb_carpenter_booking_ids)
                                    or bool(rec.meb_carpenter_project_ids))

    def _compute_meb_booking_count(self):
        partner_ids = set(self.ids)
        counts = dict.fromkeys(partner_ids, 0)
        groups = self.env['meb.customer.booking.form']._read_group(
            [('is_job', '=', False), '|', ('partner_id', 'in', self.ids), ('carpenter_id', 'in', self.ids)],
            ['partner_id', 'carpenter_id'], ['__count'])
        for customer, carpenter, count in groups:
            for partner_id in {customer.id, carpenter.id} & partner_ids:
                counts[partner_id] += count
        for rec in self:
            rec.meb_booking_count = counts[rec.id]

    def _assign_meb_code(self):
        tags = self.env['res.partner.category']
        for xmlid in ('meb.partner_tag_customer', 'meb.partner_tag_carpenter'):
            tag = self.env.ref(xmlid, raise_if_not_found=False)
            if tag:
                tags |= tag
        for rec in self.filtered(lambda p: not p.ref and p.category_id & tags):
            super(Partner, rec).write({'ref': self.env['ir.sequence'].next_by_code('meb.customer')})

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._assign_meb_code()
        return records

    def write(self, vals):
        result = super().write(vals)
        if 'category_id' in vals:
            self._assign_meb_code()
        return result

    @api.onchange('phone')
    def _onchange_meb_duplicate(self):
        for rec in self:
            phone = normalize_phone(rec.phone)
            if phone and self.search_count([('id', '!=', rec._origin.id or 0), ('meb_phone', '=', phone)], limit=1):
                return {'warning': {'title': _('Matching Phone'), 'message': _('Another contact has this telephone number. Check for duplicates.')}}

    def action_view_meb_bookings(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('MEB Bookings'), 'res_model': 'meb.customer.booking.form',
                'view_mode': 'list,form', 'domain': [('is_job', '=', False), '|', ('partner_id', '=', self.id), ('carpenter_id', '=', self.id)],
                'context': {'default_carpenter_id': self.id} if self.meb_is_carpenter
                else {'default_partner_id': self.id}}

    def action_manage_carpenter_login(self):
        self.ensure_one()
        if not self.env.user.has_group('meb.group_meb_manager') or not self.meb_is_carpenter:
            raise AccessError(_('Only an MEB manager can manage a carpenter login.'))
        return {'type': 'ir.actions.act_window', 'name': _('Carpenter Login'), 'res_model': 'meb.carpenter.login',
                'view_mode': 'form', 'target': 'new', 'context': {'default_partner_id': self.id,
                    'default_login': self.user_ids[:1].login or self.email}}
