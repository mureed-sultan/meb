from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class Project(models.Model):
    _name = 'meb.project'
    _description = 'MEB Project / Job Card'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'start_date desc, id desc'
    _rec_name = 'title'
    _check_company_auto = True

    name = fields.Char(default='New', readonly=True, copy=False, index=True)
    title = fields.Char(required=True, tracking=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company,
        domain=lambda s: [('id', 'in', s.env.companies.ids)])
    currency_id = fields.Many2one(related='company_id.currency_id')
    partner_id = fields.Many2one('res.partner', string='Customer', required=True, check_company=True, tracking=True)
    carpenter_id = fields.Many2one('res.partner', required=True, check_company=True, tracking=True,
        domain=lambda s: [('category_id', 'in', s.env.ref('meb.partner_tag_carpenter').ids)])
    bill_to = fields.Selection([('customer', 'Customer'), ('carpenter', 'Carpenter')], required=True,
        default='carpenter', tracking=True)
    billing_partner_id = fields.Many2one('res.partner', compute='_compute_billing_partner', string='Billed To')
    start_date = fields.Date(default=fields.Date.context_today, required=True)
    notes = fields.Text()
    booking_ids = fields.One2many('meb.customer.booking.form', 'project_id', readonly=True)
    main_booking_id = fields.Many2one('meb.customer.booking.form', compute='_compute_main_booking', store=True)
    payment_ids = fields.Many2many('account.payment', compute='_compute_payments',
        groups='account.group_account_invoice,account.group_account_readonly')
    amount_total = fields.Monetary(compute='_compute_totals', string='Total Billed')
    amount_received = fields.Monetary(compute='_compute_totals', string='Paid / Settled')
    amount_balance = fields.Monetary(compute='_compute_totals', string='Amount Owed')
    booking_count = fields.Integer(compute='_compute_totals', string='Bookings')
    is_closed = fields.Boolean(readonly=True, copy=False)
    state = fields.Selection([('open', 'Open'), ('progress', 'In Progress'),
        ('work_done', 'Work Completed'), ('closed', 'Closed')], compute='_compute_state', string='Status')

    @api.depends('booking_ids')
    def _compute_main_booking(self):
        for rec in self:
            rec.main_booking_id = rec.booking_ids.sorted('id')[:1]

    @api.depends('name', 'title')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s — %s' % (rec.name, rec.title)

    @api.depends('partner_id', 'carpenter_id', 'bill_to')
    def _compute_billing_partner(self):
        for rec in self:
            rec.billing_partner_id = rec.carpenter_id if rec.bill_to == 'carpenter' else rec.partner_id

    @api.depends('booking_ids.dashboard_due', 'booking_ids.dashboard_received', 'booking_ids.dashboard_balance', 'booking_ids.state')
    def _compute_totals(self):
        for rec in self:
            jobs = rec.booking_ids.filtered(lambda b: b.state not in ('draft', 'cancel'))
            rec.booking_count = len(rec.booking_ids)
            rec.amount_total = sum(jobs.mapped('dashboard_due'))
            rec.amount_received = sum(jobs.mapped('dashboard_received'))
            rec.amount_balance = sum(jobs.mapped('dashboard_balance'))

    @api.depends('booking_ids.payment_ids')
    def _compute_payments(self):
        for rec in self:
            rec.payment_ids = rec.booking_ids.payment_ids

    @api.depends('booking_ids.state', 'booking_ids.work_done', 'is_closed', 'amount_balance')
    def _compute_state(self):
        for rec in self:
            jobs = rec.booking_ids.filtered(lambda b: b.state != 'cancel')
            if not jobs or all(b.state == 'draft' for b in jobs):
                rec.state = 'open'
            elif any(b.state == 'draft' or not b.work_done for b in jobs):
                rec.state = 'progress'
            else:
                rec.state = 'closed' if rec.is_closed and rec.currency_id.is_zero(rec.amount_balance) else 'work_done'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('is_closed') or 'state' in vals:
                raise ValidationError(_('New projects must start open.'))
            company = self.env['res.company'].browse(vals.get('company_id') or self.env.company.id)
            if company not in self.env.companies:
                raise AccessError(_('Choose an active company.'))
            vals['name'] = self.env['ir.sequence'].with_company(company).next_by_code('meb.project')
        return super().create(vals_list)

    def write(self, vals):
        if {'name', 'state', 'is_closed'} & vals.keys():
            raise AccessError(_('Use the project actions to close or reopen a project.'))
        if {'company_id', 'partner_id', 'carpenter_id', 'bill_to'} & vals.keys():
            for rec in self.sorted('id'):
                rec._lock()
                if rec.booking_ids:
                    raise UserError(_('Keep the project customer, carpenter, company and Bill To unchanged after adding bookings.'))
        return super().write(vals)

    def unlink(self):
        if self.booking_ids:
            raise UserError(_('Keep projects with bookings as work and payment history.'))
        return super().unlink()

    def _lock(self):
        self.ensure_one()
        self.check_access('write')
        self.env.cr.execute('SELECT id FROM meb_project WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset()

    def _assert_open(self):
        if self.is_closed:
            raise UserError(_('Reopen the project before adding or changing its bookings.'))

    def _booking_defaults(self):
        self.ensure_one()
        last = self.booking_ids.filtered(lambda b: b.state != 'cancel').sorted(lambda b: (b.order_date, b.id))[-1:]
        kind = last.cutting_list_type_id or self.env['meb.cutting.list.type'].search([
            ('company_id', '=', self.company_id.id)], limit=1)
        return {'company_id': self.company_id.id, 'partner_id': self.partner_id.id,
                'carpenter_id': self.carpenter_id.id, 'bill_to': self.bill_to,
                'customer_name': self.partner_id.name,
                'customer_phone': self.carpenter_id.phone if self.main_booking_id.source == 'carpenter_portal' else self.partner_id.phone,
                'customer_address': self.partner_id.contact_address,
                'job_detail': self.title, 'cutting_list_type_id': kind.id}

    def action_add_booking(self):
        self.ensure_one()
        self.check_access('read')
        self._assert_open()
        defaults = self._booking_defaults()
        return {'type': 'ir.actions.act_window', 'name': _('New Project Booking'),
                'res_model': 'meb.customer.booking.form', 'view_mode': 'form',
                'context': {**{'default_' + key: value for key, value in defaults.items()}, 'default_project_id': self.id}}

    def action_view_project(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'views': [(False, 'form')]}

    def action_receive_payment(self):
        self.ensure_one()
        self.check_access('read')
        if self.currency_id.is_zero(self.amount_balance):
            raise UserError(_('There is no outstanding balance on confirmed project bookings.'))
        return {'type': 'ir.actions.act_window', 'name': _('Receive Project Payment'),
                'res_model': 'meb.advance', 'view_mode': 'form', 'target': 'new',
                'context': {'default_project_id': self.id, 'default_booking_id': False}}

    def action_complete_work(self):
        self._lock()
        self._assert_open()
        jobs = self.booking_ids.filtered(lambda b: b.state != 'cancel')
        if not jobs or any(b.state == 'draft' for b in jobs):
            raise UserError(_('Confirm or cancel every draft booking before completing project work.'))
        for booking in jobs.filtered(lambda b: not b.work_done).sorted('id'):
            booking.action_complete_work()
        return True

    def action_close(self):
        self._lock()
        if self.state != 'work_done' or not self.currency_id.is_zero(self.amount_balance):
            raise UserError(_('Complete all project work and settle the full balance before closing.'))
        super().write({'is_closed': True})
        self.message_post(body=_('Project closed: work completed and balance settled.'))
        return True

    def action_reopen(self):
        self._lock()
        super().write({'is_closed': False})
        self.message_post(body=_('Project reopened.'))
        return True
