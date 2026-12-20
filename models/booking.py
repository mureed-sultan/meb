import csv
import hashlib
import io
import json
import math
import secrets
from copy import deepcopy
from decimal import Decimal
from odoo import api, fields, models, Command, _
from odoo.exceptions import AccessError, UserError, ValidationError
from .meb_calc import panel, sheets, rounded, to_mm, from_mm, billing_feet
from .partner import normalize_phone
from .cutting import cutting_plan
from .cutting_diagram import sheet_diagram, piece_diagram, sheet_sections


class Booking(models.Model):
    _name = 'meb.customer.booking.form'
    _description = 'MEB Customer Booking Form'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'portal.mixin']
    _order = 'order_date desc, id desc'
    _check_company_auto = True

    name = fields.Char(default='New', readonly=True, copy=False, index=True)
    company_id = fields.Many2one('res.company', required=True, index=True, default=lambda s: s.env.company,
                                domain=lambda s: [('id', 'in', s.env.companies.ids)])
    currency_id = fields.Many2one(related='company_id.currency_id', store=True)
    order_date = fields.Date(default=fields.Date.context_today, required=True)
    delivery_date = fields.Date()
    user_id = fields.Many2one('res.users', default=lambda s: s.env.user, tracking=True, check_company=True)
    state = fields.Selection([('draft', 'Draft'), ('confirmed', 'Confirmed'), ('ordered', 'Ordered'),
        ('invoiced', 'Invoiced'), ('done', 'Done'), ('cancel', 'Cancelled')],
        default='draft', required=True, readonly=True, copy=False, tracking=True, index=True)
    source = fields.Selection([('backend', 'Backend'), ('portal', 'Portal'), ('carpenter_portal', 'Carpenter Website')], default='backend', readonly=True)
    project_id = fields.Many2one('meb.project', string='Project', check_company=True, copy=False, index=True, ondelete='restrict',
        help='Group this job with other visits for the same project, with a shared customer, carpenter and balance.')
    project_closed = fields.Boolean(related='project_id.is_closed')
    is_job = fields.Boolean(compute='_compute_is_job', store=True, index=True)
    order_name = fields.Char(compute='_compute_job_number', string='Booking No.')
    job_number = fields.Integer(compute='_compute_job_number', string='Job')
    order_job_ids = fields.One2many('meb.customer.booking.form', compute='_compute_order_jobs', string='Jobs')
    order_total = fields.Monetary(compute='_compute_order_totals', string='Total Billed')
    order_received = fields.Monetary(compute='_compute_order_totals', string='Total Paid / Settled')
    order_balance = fields.Monetary(compute='_compute_order_totals', string='Total Due')
    order_panels = fields.Integer(compute='_compute_order_totals', string='Total Pieces')
    order_edging_ft = fields.Float(compute='_compute_order_totals', string='Total Edging (ft)', digits=(16, 2))
    order_job_count = fields.Integer(compute='_compute_order_totals', string='Jobs')
    order_state = fields.Selection([('open', 'Draft'), ('progress', 'In Progress'), ('work_done', 'Work Completed'),
        ('closed', 'Closed'), ('cancel', 'Cancelled')], compute='_compute_order_totals', string='Order Status')
    order_payment_status = fields.Selection([('unpaid', 'Unpaid'), ('partial', 'Partially Paid'), ('paid', 'Paid')],
        compute='_compute_order_totals', string='Payment Status')
    partner_id = fields.Many2one('res.partner', string='Customer', check_company=True, tracking=True, index=True,
                                 default=lambda s: s.env.company.meb_default_partner_id)
    carpenter_id = fields.Many2one('res.partner', string='Carpenter', check_company=True, tracking=True, index=True,
        domain=lambda s: [('category_id', 'in', s.env.ref('meb.partner_tag_carpenter').ids)])
    bill_to = fields.Selection([('customer', 'Customer'), ('carpenter', 'Carpenter')], default='carpenter', required=True, tracking=True)
    billing_partner_id = fields.Many2one('res.partner', string='Billed To', compute='_compute_billing_partner', store=True, check_company=True, index=True)
    work_done = fields.Boolean(string='Work Completed', readonly=True, copy=False, tracking=True)
    partner_ref = fields.Char(related='partner_id.ref')
    partner_category_ids = fields.Many2many(related='partner_id.category_id')
    customer_name = fields.Char(required=True)
    customer_phone = fields.Char(required=True, index=True)
    customer_phone_sanitized = fields.Char(compute='_compute_phone', store=True, index=True)
    customer_email = fields.Char()
    customer_address = fields.Char()
    size_unit = fields.Selection([('inch', 'Inches'), ('mm', 'Millimetres'), ('cm', 'CM (Centimetres)')], default='inch', required=True)
    cutting_list_type_id = fields.Many2one('meb.cutting.list.type', check_company=True, required=True)
    edging_product_id = fields.Many2one('product.product', check_company=True, required=True,
        domain="[('meb_product_kind', '=', 'edging')]", default=lambda s: s.env.company.meb_default_edging_product_id)
    job_detail = fields.Char()
    suggested_partner_ids = fields.Many2many('res.partner', compute='_compute_suggestions')
    suggested_partner_id = fields.Many2one('res.partner', string='Suggested Customer',
        domain="[('id', 'in', suggested_partner_ids)]", check_company=True)
    pricelist_id = fields.Many2one('product.pricelist', check_company=True,
                                  domain="[('currency_id', '=', currency_id)]")
    sheet_waste_pct = fields.Float(default=lambda s: s.env.company.meb_sheet_waste_pct)
    cutting_kerf_mm = fields.Float(default=5, string='Saw Cut Width (mm)', digits=(12, 3))
    cutting_layout = fields.Json(compute='_compute_cutting_layout')
    cutting_plan = fields.Json(compute='_compute_cutting_plan')
    edging_allowance_mm = fields.Float(default=lambda s: s.env.company.meb_edging_allowance_mm, digits=(12, 3))
    edging_round_ft = fields.Selection([('none', 'None'), ('1', 'One Foot'), ('0.5', 'Half Foot')], default=lambda s: s.env.company.meb_edging_round_ft, required=True)
    line_ids = fields.One2many('meb.customer.booking.form.line', 'booking_id', copy=True)
    inventory_ids = fields.One2many('meb.booking.inventory', 'booking_id', string='Customer Sheet Inventory', copy=False)
    next_sheet_product_id = fields.Many2one('product.product', compute='_compute_next_sheet', check_company=True)
    sheet_summary_ids = fields.One2many('meb.booking.sheet.summary', 'booking_id', copy=True)
    charge_line_ids = fields.One2many('meb.booking.charge.line', 'booking_id', copy=True)
    note = fields.Text(string='Remarks / Workshop Notes')
    internal_notes = fields.Html(groups='meb.group_meb_user')
    attachment_ids = fields.Many2many('ir.attachment', 'meb_booking_attachment_rel', 'booking_id', 'attachment_id', copy=False)
    submission_key = fields.Char(readonly=True, copy=False, groups='base.group_system')
    access_token = fields.Char(readonly=True, copy=False, groups='meb.group_meb_user')
    sale_order_id = fields.Many2one('sale.order', readonly=True, copy=False, check_company=True)
    sale_sync_hash = fields.Char(readonly=True, copy=False)
    sale_order_outdated = fields.Boolean(compute='_compute_outdated')
    invoice_ids = fields.Many2many('account.move', compute='_compute_documents', compute_sudo=True)
    payment_ids = fields.One2many('account.payment', 'meb_booking_id', readonly=True)
    invoice_count = fields.Integer(compute='_compute_documents', compute_sudo=True)
    invoice_posted = fields.Boolean(compute='_compute_documents', compute_sudo=True)
    payment_count = fields.Integer(compute='_compute_documents', compute_sudo=True)
    attachment_count = fields.Integer(compute='_compute_documents', compute_sudo=True, string='Submitted Files')
    order_invoice_count = fields.Integer(compute='_compute_documents', compute_sudo=True)
    order_payment_count = fields.Integer(compute='_compute_documents', compute_sudo=True)
    total_panels = fields.Integer(compute='_compute_physical', store=True)
    total_edging_in = fields.Float(compute='_compute_physical', store=True, digits=(16, 2))
    total_edging_ft = fields.Float(compute='_compute_physical', store=True, digits=(16, 2))
    total_edging_m = fields.Float(compute='_compute_physical', store=True, digits=(16, 3))
    edging_qty = fields.Float(compute='_compute_edging_qty', store=True, readonly=False, digits=(16, 2))
    edging_rate = fields.Monetary(compute='_compute_edging_rate', store=True, readonly=False)
    edging_amount = fields.Monetary(compute='_compute_amounts', store=True)
    sheet_qty_total = fields.Float(compute='_compute_amounts', store=True)
    legacy_sheet_billing = fields.Boolean(default=False, readonly=True, copy=False)
    sheet_service_qty = fields.Float(compute='_compute_sheet_service_qty', store=True, readonly=False,
        string='Sheets Processed', help='Auto-filled from the total sheets in Sheet Sketches. You can edit it; changing cutting dimensions, quantities or sheet sizes recalculates it.')
    sheet_service_rate = fields.Monetary(string='Cutting Price / Sheet')
    sheet_amount = fields.Monetary(compute='_compute_amounts', store=True)
    charges_amount = fields.Monetary(compute='_compute_amounts', store=True)
    amount_total = fields.Monetary(compute='_compute_amounts', store=True, string='Total (Tax Excluded)')
    discount_amount = fields.Monetary()
    amount_net = fields.Monetary(compute='_compute_amounts', store=True, string='Net (Tax Excluded)')
    # MEB staff can see booking totals; accounting documents retain their own access rules.
    advance_amount = fields.Monetary(compute='_compute_balance', compute_sudo=True)
    amount_due = fields.Monetary(compute='_compute_balance', compute_sudo=True, string='Job Total')
    amount_received = fields.Monetary(compute='_compute_balance', compute_sudo=True, string='Settled Amount')
    amount_balance = fields.Monetary(compute='_compute_balance', compute_sudo=True)
    dashboard_due = fields.Monetary(compute='_compute_dashboard_balance', compute_sudo=True, store=True,
        string='Dashboard Job Total')
    dashboard_received = fields.Monetary(compute='_compute_dashboard_balance', compute_sudo=True, store=True,
        string='Dashboard Paid')
    dashboard_balance = fields.Monetary(compute='_compute_dashboard_balance', compute_sudo=True, store=True,
        string='Dashboard Balance Due')
    dashboard_inventory_qty = fields.Integer(compute='_compute_dashboard_inventory', store=True,
        string='Sheets in Inventory')
    dashboard_inventory_summary = fields.Char(compute='_compute_dashboard_inventory_summary', string='Inventory by Sheet Type')
    payment_status = fields.Selection([('unpaid', 'Unpaid'), ('partial', 'Partially Paid'), ('paid', 'Paid')], compute='_compute_balance', compute_sudo=True)
    cancel_reason = fields.Text(readonly=True, copy=False)

    @api.depends('project_id.main_booking_id')
    def _compute_is_job(self):
        for rec in self:
            rec.is_job = bool(rec.project_id.main_booking_id and rec.project_id.main_booking_id != rec)

    @api.depends('name', 'project_id.main_booking_id.name', 'project_id.booking_ids')
    def _compute_job_number(self):
        for rec in self:
            jobs = rec.project_id.booking_ids.sorted('id')
            rec.order_name = rec.project_id.main_booking_id.name or rec.name
            rec.job_number = jobs.ids.index(rec.id) + 1 if rec.id in jobs.ids else len(jobs) + 1

    @api.depends('project_id.booking_ids')
    def _compute_order_jobs(self):
        for rec in self:
            rec.order_job_ids = rec.project_id.booking_ids.sorted('id') or rec._origin

    @api.depends('project_id.amount_total', 'project_id.amount_received', 'project_id.amount_balance', 'project_id.state',
                 'project_id.booking_ids.total_panels', 'project_id.booking_ids.total_edging_ft', 'project_id.booking_ids.state',
                 'amount_due', 'amount_received', 'amount_balance', 'total_panels', 'total_edging_ft', 'state', 'work_done')
    def _compute_order_totals(self):
        for rec in self:
            jobs = (rec.project_id.booking_ids or rec).filtered(lambda job: job.state != 'cancel')
            rec.order_job_count = len(rec.project_id.booking_ids or rec)
            rec.order_panels = sum(jobs.mapped('total_panels'))
            rec.order_edging_ft = sum(jobs.mapped('total_edging_ft'))
            rec.order_total = rec.project_id.amount_total if rec.project_id else rec.amount_due
            rec.order_received = rec.project_id.amount_received if rec.project_id else rec.amount_received
            rec.order_balance = rec.project_id.amount_balance if rec.project_id else rec.amount_balance
            rec.order_state = rec.project_id.state if rec.project_id else (
                'cancel' if rec.state == 'cancel' else 'closed' if rec.state == 'done' else
                'work_done' if rec.work_done else 'open' if rec.state == 'draft' else 'progress')
            rec.order_payment_status = ('paid' if rec.currency_id.is_zero(rec.order_balance) else
                                        'partial' if rec.order_received else 'unpaid')

    @api.depends('name', 'is_job', 'project_id.main_booking_id.name', 'project_id.booking_ids')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s / Job %s' % (rec.order_name, rec.job_number) if rec.is_job else rec.name

    @api.constrains('size_unit')
    def _check_size_unit(self):
        self.line_ids._check_panel()

    @api.onchange('project_id')
    def _onchange_project(self):
        if self.project_id:
            defaults = self.project_id._booking_defaults()
            self.update({key: value for key, value in defaults.items()
                         if key not in ('job_detail', 'cutting_list_type_id') or not self[key]})
            self._onchange_partner()

    @api.constrains('project_id', 'partner_id', 'carpenter_id', 'bill_to', 'company_id')
    def _check_project(self):
        for rec in self.filtered('project_id'):
            project = rec.project_id
            if (rec.company_id != project.company_id or rec.partner_id != project.partner_id
                    or rec.carpenter_id != project.carpenter_id or rec.bill_to != project.bill_to):
                raise ValidationError(_('The booking customer, carpenter, company and Bill To must match its project.'))

    @api.depends('partner_id', 'carpenter_id', 'bill_to')
    def _compute_billing_partner(self):
        for rec in self:
            rec.billing_partner_id = rec.carpenter_id if rec.bill_to == 'carpenter' else rec.partner_id

    @api.constrains('bill_to', 'carpenter_id', 'partner_id', 'billing_partner_id')
    def _check_carpenter(self):
        for rec in self:
            if rec.bill_to == 'carpenter' and not rec.carpenter_id:
                raise ValidationError(_('Choose a carpenter when billing the carpenter.'))
            expected = rec.carpenter_id if rec.bill_to == 'carpenter' else rec.partner_id
            if rec.billing_partner_id != expected:
                raise ValidationError(_('Billed To must match the contact selected by Bill To.'))

    @api.depends('edging_product_id', 'pricelist_id', 'order_date', 'edging_qty', 'company_id')
    def _compute_edging_rate(self):
        for rec in self:
            rec.edging_rate = rec._price(rec.edging_product_id, rec.edging_qty or 1)

    @api.depends('line_ids.length_mm', 'line_ids.width_mm', 'line_ids.qty', 'line_ids.panel_name',
                 'line_ids.sequence', 'line_ids.sheet_product_id', 'cutting_kerf_mm',
                 'line_ids.sheet_product_id.meb_sheet_length_mm',
                 'line_ids.sheet_product_id.meb_sheet_width_mm', 'line_ids.sheet_product_id.meb_allow_rotation',
                 'line_ids.sheet_product_id.display_name')
    def _compute_cutting_layout(self):
        for rec in self:
            plans = []
            for product, lines in rec.line_ids.grouped('sheet_product_id').items():
                if not product:
                    continue
                lines = lines.sorted('sequence')
                plan = cutting_plan([{'length_mm': line.length_mm, 'width_mm': line.width_mm,
                                      'qty': line.qty, 'label': line.panel_name or str(index)}
                                     for index, line in enumerate(lines, 1)],
                                    product.meb_sheet_length_mm, product.meb_sheet_width_mm,
                                    rec.cutting_kerf_mm, product.meb_allow_rotation)
                plan.update(piece_count=sum(lines.mapped('qty')), kerf_mm=rec.cutting_kerf_mm)
                plans.append(dict(plan, product_id=product.id, name=product.display_name))
            rec.cutting_layout = plans

    @api.depends('cutting_layout', 'line_ids.edge_l1', 'line_ids.edge_l2', 'line_ids.edge_w1', 'line_ids.edge_w2')
    def _compute_cutting_plan(self):
        for rec in self:
            plans = deepcopy(rec.cutting_layout or [])
            lines_by_product = rec.line_ids.grouped('sheet_product_id')
            for plan in plans:
                product = self.env['product.product'].browse(plan['product_id'])
                lines = lines_by_product[product].sorted('sequence')
                copies = {}
                for board in plan['sheets']:
                    for piece in board['pieces']:
                        line = lines[piece['row'] - 1]
                        copies[piece['row']] = copies.get(piece['row'], 0) + 1
                        piece.update(number='%s.%s' % (line.serial_no, copies[piece['row']]),
                            edges=[line.edge_l1, line.edge_l2, line.edge_w1, line.edge_w2],
                            clearances={'left': piece['x'], 'top': piece['y'],
                                'right': round(plan['length_mm'] - piece['x'] - piece['length'], 3),
                                'bottom': round(plan['width_mm'] - piece['y'] - piece['width'], 3)})
                        piece['diagram'] = piece_diagram(piece)
                    board['sections'] = sheet_sections(plan, board)
                    board['diagram'] = sheet_diagram(plan, board)
            rec.cutting_plan = plans

    @api.depends('line_ids.length_mm', 'line_ids.width_mm', 'line_ids.qty', 'line_ids.sheet_product_id',
                 'cutting_kerf_mm', 'line_ids.sheet_product_id.meb_sheet_length_mm',
                 'line_ids.sheet_product_id.meb_sheet_width_mm', 'line_ids.sheet_product_id.meb_allow_rotation')
    def _compute_sheet_service_qty(self):
        for rec in self:
            rec.sheet_service_qty = sum(plan['sheet_count'] for plan in rec.cutting_layout or [])

    def action_use_sketch_sheet_count(self):
        self._assert_editable()
        self._compute_sheet_service_qty()
        return True

    @api.depends('line_ids.sheet_product_id', 'line_ids.sequence', 'company_id')
    def _compute_next_sheet(self):
        products = self.env['product.product']
        for rec in self:
            lines = rec.line_ids.filtered(lambda line: line.sheet_product_id.active
                and line.sheet_product_id.meb_product_kind == 'sheet'
                and (not line.sheet_product_id.company_id or line.sheet_product_id.company_id == rec.company_id))
            sheet = lines.sorted('sequence')[-1:].sheet_product_id
            if not sheet:
                domain = [('meb_product_kind', '=', 'sheet'), ('company_id', 'in', [False, rec.company_id.id])]
                sheet = products.search(domain + [('name', '=ilike', 'LCB%')], limit=1) or products.search(domain, limit=1)
            rec.next_sheet_product_id = sheet

    @api.onchange('line_ids')
    def _onchange_sheet_summary(self):
        for rec in self:
            products = rec.line_ids.sheet_product_id
            rows = rec.sheet_summary_ids.filtered(lambda row: row.sheet_product_id in products)
            for product in products - rows.sheet_product_id:
                rows += self.env['meb.booking.sheet.summary'].new({
                    'booking_id': rec, 'sheet_product_id': product.id})
            rec.sheet_summary_ids = rows

    _submission_unique = models.Constraint('UNIQUE(submission_key)', 'This booking was already submitted.')
    _sale_unique = models.Constraint('UNIQUE(sale_order_id)', 'A sales order can belong to only one booking.')

    @api.depends('customer_phone', 'company_id')
    def _compute_phone(self):
        for rec in self:
            rec.customer_phone_sanitized = normalize_phone(rec.customer_phone)

    @api.depends('customer_phone_sanitized', 'company_id', 'source', 'project_id.main_booking_id.source')
    def _compute_suggestions(self):
        for rec in self:
            rec.suggested_partner_ids = self.env['res.partner'].search([
                ('meb_phone', '=', rec.customer_phone_sanitized), ('company_id', 'in', [False, rec.company_id.id])], limit=10
            ) if rec.customer_phone_sanitized and not rec._uses_carpenter_phone() else False

    @api.depends('sale_order_id.invoice_ids', 'sale_order_id.invoice_ids.state', 'payment_ids', 'attachment_ids',
                 'project_id.booking_ids.sale_order_id.invoice_ids', 'project_id.booking_ids.payment_ids')
    def _compute_documents(self):
        for rec in self:
            rec.invoice_ids = rec.sale_order_id.invoice_ids
            rec.invoice_count = len(rec.invoice_ids)
            active_invoices = rec.invoice_ids.filtered(lambda invoice: invoice.state != 'cancel' and invoice.move_type == 'out_invoice')
            rec.invoice_posted = bool(active_invoices) and all(invoice.state == 'posted' for invoice in active_invoices)
            rec.payment_count = len(rec.payment_ids)
            rec.attachment_count = len(rec.attachment_ids)
            jobs = rec.project_id.booking_ids or rec
            rec.order_invoice_count = len(jobs.sale_order_id.invoice_ids)
            rec.order_payment_count = len(jobs.payment_ids)

    @api.depends('line_ids.qty', 'line_ids.edging_in', 'line_ids.edging_ft', 'line_ids.edging_mm')
    def _compute_physical(self):
        for rec in self:
            rec.total_panels = sum(rec.line_ids.mapped('qty'))
            rec.total_edging_in = rounded(sum((Decimal(str(l.edging_in)) for l in rec.line_ids), Decimal(0)))
            rec.total_edging_ft = rounded(sum((Decimal(str(l.edging_ft)) for l in rec.line_ids), Decimal(0)))
            rec.total_edging_m = rounded(sum(rec.line_ids.mapped('edging_mm')) / 1000, 3)

    @api.depends('total_edging_ft', 'edging_round_ft')
    def _compute_edging_qty(self):
        for rec in self:
            rec.edging_qty = billing_feet(rec.total_edging_ft, rec.edging_round_ft)

    @api.depends('edging_qty', 'edging_rate', 'discount_amount', 'sheet_summary_ids.amount',
                 'sheet_summary_ids.qty', 'sheet_summary_ids.customer_supplied', 'charge_line_ids.amount',
                 'sheet_service_qty', 'sheet_service_rate', 'legacy_sheet_billing')
    def _compute_amounts(self):
        for rec in self:
            rec.edging_amount = rec.currency_id.round(rec.edging_qty * rec.edging_rate)
            rec.sheet_qty_total = sum(rec.sheet_summary_ids.mapped('qty')) if rec.legacy_sheet_billing else rec.sheet_service_qty
            rec.sheet_amount = (sum(rec.sheet_summary_ids.mapped('amount')) if rec.legacy_sheet_billing
                                else rec.currency_id.round(rec.sheet_service_qty * rec.sheet_service_rate))
            rec.charges_amount = sum(rec.charge_line_ids.mapped('amount'))
            rec.amount_total = rec.edging_amount + rec.sheet_amount + rec.charges_amount
            rec.amount_net = rec.amount_total - rec.discount_amount

    @api.depends('payment_ids.state', 'payment_ids.amount', 'payment_ids.date', 'payment_ids.currency_id',
                 'payment_ids.move_id.state', 'amount_net', 'currency_id', 'company_id',
                 'sale_order_id.invoice_ids.amount_residual', 'sale_order_id.invoice_ids.amount_total',
                 'sale_order_id.invoice_ids.state', 'payment_ids.move_id.line_ids.amount_residual',
                 'payment_ids.move_id.line_ids.amount_residual_currency')
    def _compute_balance(self):
        for rec in self:
            paid = rec.payment_ids.filtered(lambda p: p.state in ('paid', 'reconciled') and p.move_id.state == 'posted')
            rec.advance_amount = sum(p.currency_id._convert(p.amount, rec.currency_id, rec.company_id, p.date) for p in paid)
            invoices = rec.invoice_ids.filtered(lambda i: i.state == 'posted' and i.move_type == 'out_invoice')
            if invoices:
                rec.amount_due = sum(invoices.mapped('amount_total'))
                credit = sum(abs(l.amount_residual_currency) if l.currency_id == rec.currency_id else abs(l.amount_residual)
                             for l in paid.move_id.line_ids if l.account_id.account_type == 'asset_receivable' and not l.reconciled)
                rec.amount_balance = max(sum(invoices.mapped('amount_residual')) - credit, 0)
            else:
                rec.amount_due = rec.amount_net
                rec.amount_balance = max(rec.amount_net - rec.advance_amount, 0)
            rec.amount_received = max(rec.amount_due - rec.amount_balance, 0)
            rec.payment_status = 'paid' if rec.currency_id.is_zero(rec.amount_balance) else ('partial' if rec.amount_received else 'unpaid')

    # Keep stored totals on source fields to avoid multiplying balance dependency paths.
    @api.depends('payment_ids.state', 'payment_ids.amount', 'payment_ids.date', 'payment_ids.currency_id',
                 'payment_ids.move_id.state', 'amount_net', 'currency_id', 'company_id', 'state',
                 'sale_order_id.invoice_ids.amount_residual', 'sale_order_id.invoice_ids.amount_total',
                 'sale_order_id.invoice_ids.state', 'payment_ids.move_id.line_ids.amount_residual',
                 'payment_ids.move_id.line_ids.amount_residual_currency')
    def _compute_dashboard_balance(self):
        for rec in self:
            rec.dashboard_due = rec.amount_due
            rec.dashboard_received = rec.amount_received
            rec.dashboard_balance = rec.amount_balance if rec.state not in ('draft', 'cancel') else 0

    @api.depends('inventory_ids.on_hand_qty')
    def _compute_dashboard_inventory(self):
        for rec in self:
            rec.dashboard_inventory_qty = sum(rec.inventory_ids.mapped('on_hand_qty'))

    @api.depends('inventory_ids.on_hand_qty', 'inventory_ids.sheet_product_id.name')
    def _compute_dashboard_inventory_summary(self):
        for rec in self:
            lines = rec.inventory_ids.filtered(lambda row: row.on_hand_qty)
            rec.dashboard_inventory_summary = ', '.join(
                '%s: %s' % (row.sheet_product_id.display_name, row.on_hand_qty) for row in lines)

    def _compute_access_url(self):
        super()._compute_access_url()
        for rec in self:
            rec.access_url = '/meb/booking/%s' % rec.id

    def _portal_ensure_token(self):
        self.ensure_one()
        if not self.sudo().access_token:
            super(Booking, self.sudo()).write({'access_token': secrets.token_urlsafe(32)})
        return self.sudo().access_token

    def _price(self, product, qty=1):
        self.ensure_one()
        if not product:
            return 0
        if self.pricelist_id:
            return self.pricelist_id._get_product_price(product, qty, date=self.order_date)
        return product.with_company(self.company_id).list_price

    @api.onchange('partner_id')
    def _onchange_partner(self):
        if self.partner_id:
            self.customer_name = self.partner_id.name
            self.customer_phone = self.carpenter_id.phone if self._uses_carpenter_phone() else self.partner_id.phone
            self.customer_email = self.partner_id.email
            self.customer_address = self.partner_id.contact_address
            self.pricelist_id = self.partner_id.with_company(self.company_id).property_product_pricelist
            self._onchange_pricelist()

    @api.onchange('edging_product_id', 'pricelist_id', 'order_date')
    def _onchange_pricelist(self):
        self.edging_rate = self._price(self.edging_product_id, self.edging_qty or 1) if self.edging_product_id else 0
        for row in self.sheet_summary_ids.filtered(lambda row: row.booking_id.legacy_sheet_billing):
            row.rate = self._price(row.sheet_product_id, row.qty or 1)

    @api.constrains('customer_phone', 'sheet_waste_pct', 'edging_allowance_mm', 'edging_qty', 'edging_rate',
                    'discount_amount', 'pricelist_id', 'company_id', 'edging_product_id', 'delivery_date', 'order_date', 'cutting_kerf_mm',
                    'sheet_service_qty', 'sheet_service_rate')
    def _check_values(self):
        for rec in self:
            if not normalize_phone(rec.customer_phone) or len(rec.customer_phone) > 40:
                raise ValidationError(_('Enter a telephone number of up to 40 characters.'))
            if not math.isfinite(rec.sheet_waste_pct) or not 0 <= rec.sheet_waste_pct <= 100:
                raise ValidationError(_('Waste must be between 0 and 100 percent.'))
            if any(not math.isfinite(v) or v < 0 for v in (rec.edging_allowance_mm, rec.edging_qty, rec.edging_rate,
                    rec.discount_amount, rec.cutting_kerf_mm, rec.sheet_service_qty, rec.sheet_service_rate)):
                raise ValidationError(_('Billing values must be finite and non-negative.'))
            if rec.pricelist_id and rec.pricelist_id.currency_id != rec.currency_id:
                raise ValidationError(_('Use a pricelist in the company currency.'))
            if rec.edging_product_id.meb_product_kind != 'edging':
                raise ValidationError(_('Select an edging product.'))
            if rec.delivery_date and rec.delivery_date < rec.order_date:
                raise ValidationError(_('Delivery cannot precede the order date.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            project = self.env['meb.project'].browse(vals.get('project_id', self.env.context.get('default_project_id')))
            if project:
                project._lock()
                project._assert_open()
                vals.setdefault('project_id', project.id)
                for key, value in project._booking_defaults().items():
                    vals.setdefault(key, value)
            if vals.get('state', 'draft') != 'draft' or vals.get('sale_order_id') or vals.get('sale_sync_hash'):
                raise ValidationError(_('New bookings must start in Draft without commercial documents.'))
            company = self.env['res.company'].browse(vals.get('company_id') or self.env.company.id)
            if not self.env.su and company not in self.env.companies:
                raise UserError(_('Activate company "%s" in the top-right company switcher before creating this booking.', company.display_name))
            vals['name'] = self.env['ir.sequence'].with_company(company).next_by_code('meb.booking')
            vals.setdefault('sheet_waste_pct', company.meb_sheet_waste_pct)
            vals.setdefault('edging_allowance_mm', company.meb_edging_allowance_mm)
            vals.setdefault('edging_round_ft', company.meb_edging_round_ft)
            partner = self.env['res.partner'].browse(vals.get('partner_id'))
            if partner:
                vals.setdefault('customer_name', partner.name)
                vals.setdefault('pricelist_id', partner.with_company(company).property_product_pricelist.id)
        # The form also sends its live summaries. Defer child synchronization
        # until both one2many command lists have been applied to avoid duplicates.
        records = super(Booking, self.with_context(meb_defer_sheet_sync=True)).create(vals_list).with_env(self.env)
        records.filtered(lambda rec: rec.source in ('backend', 'carpenter_portal'))._register_contacts()
        for rec, vals in zip(records, vals_list):
            if 'edging_rate' not in vals:
                rec.edging_rate = rec._price(rec.edging_product_id, rec.edging_qty or 1)
        records._sync_sheet_summary()
        for rec, vals in zip(records, vals_list):
            if 'sheet_service_qty' in vals:
                super(Booking, rec).write({'sheet_service_qty': vals['sheet_service_qty']})
        return records

    def _prepare_create_values(self, vals_list):
        vals_list = super()._prepare_create_values(vals_list)
        # Generate tokens after checking the caller's fields, without granting token access.
        for vals in vals_list:
            vals['access_token'] = secrets.token_urlsafe(32)
        return vals_list

    def copy_data(self, default=None):
        default = dict(default or {}, state='draft', sale_sync_hash=False, sale_order_id=False,
                       source='backend', submission_key=False, sheet_summary_ids=[])
        return super().copy_data(default)

    def _assert_editable(self):
        for project in self.project_id.sorted('id'):
            project._lock()
        for rec in self:
            if rec.project_id:
                rec.project_id._assert_open()
            if rec.state not in ('draft', 'confirmed', 'ordered') or (rec.sale_order_id and rec.sale_order_id.state not in ('draft', 'sent')):
                raise UserError(_('This booking is locked for commercial edits.'))

    def write(self, vals):
        if {'name', 'access_token', 'access_url', 'sale_order_id', 'state', 'sale_sync_hash', 'submission_key', 'source', 'cancel_reason', 'work_done'} & vals.keys():
            raise AccessError(_('Workflow and security fields can only be changed by dedicated actions.'))
        allowed_locked = {'message_follower_ids', 'message_ids', 'activity_ids', 'internal_notes', 'note', 'attachment_ids', 'user_id'}
        if 'project_id' in vals:
            if any(rec.state != 'draft' or rec.sale_order_id or rec.payment_ids for rec in self):
                raise UserError(_('Choose the project while the booking is still a draft without sales or payment history.'))
            for project in (self.project_id | self.env['meb.project'].browse(vals['project_id'])).sorted('id'):
                project._lock()
                project._assert_open()
        if vals.keys() - allowed_locked:
            self._assert_editable()
        if 'company_id' in vals and any(rec.company_id.id != vals['company_id'] for rec in self):
            raise UserError(_('Create a separate booking for a different company.'))
        if {'partner_id', 'carpenter_id', 'bill_to'} & vals.keys() and self.payment_ids.filtered(lambda p: p.state not in ('draft', 'canceled', 'rejected')):
            raise UserError(_('The customer, carpenter and billed party cannot change after a payment.'))
        result = super(Booking, self.with_context(meb_defer_sheet_sync=True)).write(vals)
        if 'partner_id' in vals and 'pricelist_id' not in vals:
            for rec in self:
                rec.pricelist_id = rec.partner_id.with_company(rec.company_id).property_product_pricelist
        if {'partner_id', 'pricelist_id', 'edging_product_id'} & vals.keys():
            for rec in self:
                if 'edging_rate' not in vals:
                    super(Booking, rec).write({'edging_rate': rec._price(rec.edging_product_id, rec.edging_qty or 1)})
                if {'partner_id', 'pricelist_id'} & vals.keys():
                    for row in rec.sheet_summary_ids.filtered(lambda row: row.booking_id.legacy_sheet_billing):
                        row.rate = rec._price(row.sheet_product_id, row.qty or 1)
        if 'line_ids' in vals:
            self._sync_sheet_summary()
        if {'partner_id', 'carpenter_id', 'customer_name', 'customer_phone', 'customer_address'} & vals.keys():
            self.filtered(lambda rec: rec.source in ('backend', 'carpenter_portal'))._register_contacts()
        if 'line_ids' in vals and 'sheet_service_qty' in vals:
            super().write({'sheet_service_qty': vals['sheet_service_qty']})
        return result

    def unlink(self):
        if any(rec.project_id.main_booking_id == rec and len(rec.project_id.booking_ids) > 1 for rec in self):
            raise UserError(_('Keep the original booking while it contains other jobs.'))
        if any(r.state != 'draft' or r.sale_order_id or r.payment_ids for r in self):
            raise UserError(_('Only draft bookings without commercial history may be deleted.'))
        return super().unlink()

    def _lock(self):
        self.ensure_one()
        self.check_access('write')
        if self.project_id:
            self.project_id._lock()
        self.env.cr.execute('SELECT id FROM meb_customer_booking_form WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset()

    def _set_state(self, state):
        if self.project_id.is_closed and state in ('draft', 'confirmed', 'cancel'):
            raise UserError(_('Reopen the project before changing its booking status.'))
        super().write({'state': state})
        self.message_post(body=_('Booking status: %s', dict(self._fields['state'].selection)[state]))

    def _sync_sheet_summary(self):
        if self.env.context.get('meb_defer_sheet_sync'):
            return
        for rec in self:
            expected = set(rec.line_ids.sheet_product_id.ids)
            present = {m.sheet_product_id.id: m for m in rec.sheet_summary_ids}
            for product_id, row in present.items():
                if product_id not in expected:
                    row.unlink()
            for product_id in expected - present.keys():
                self.env['meb.booking.sheet.summary'].create({'booking_id': rec.id,
                    'sheet_product_id': product_id})

    def action_use_suggested_partner(self):
        self.ensure_one()
        self._assert_editable()
        partner = self.suggested_partner_id or self.suggested_partner_ids[:1]
        if not partner or partner not in self.suggested_partner_ids:
            raise UserError(_('Select a customer with an exact phone match.'))
        self.partner_id = partner
        partner.write({'category_id': [Command.link(self.env.ref('meb.partner_tag_customer').id)]})
        return True

    def _uses_carpenter_phone(self):
        self.ensure_one()
        return self.source == 'carpenter_portal' or self.project_id.main_booking_id.source == 'carpenter_portal'

    def _register_contacts(self):
        customer_tag = self.env.ref('meb.partner_tag_customer')
        carpenter_tag = self.env.ref('meb.partner_tag_carpenter')
        for rec in self:
            partner = rec.partner_id
            default = rec.company_id.meb_default_partner_id
            new_customer = (partner == default and partner
                and (rec.customer_name or '').strip().casefold() != (partner.name or '').strip().casefold()
                and normalize_phone(rec.customer_phone) != normalize_phone(partner.phone))
            if not partner or new_customer:
                matches = rec.suggested_partner_ids
                if len(matches) > 1 or (matches and (matches.name or '').strip().casefold() != rec.customer_name.strip().casefold()):
                    raise UserError(_('This phone already belongs to another contact. Select the customer in the Customer field.'))
                partner = matches or self.env['res.partner'].create({
                    'name': rec.customer_name, 'phone': False if rec._uses_carpenter_phone() else rec.customer_phone,
                    'street': rec.customer_address,
                    'company_id': rec.company_id.id, 'category_id': [Command.link(customer_tag.id)]})
                rec.write({'partner_id': partner.id, 'pricelist_id': rec.pricelist_id.id
                    or partner.with_company(rec.company_id).property_product_pricelist.id})
            for contact, tag in ((partner, customer_tag), (rec.carpenter_id, carpenter_tag)):
                if contact and tag not in contact.category_id:
                    contact.write({'category_id': [Command.link(tag.id)]})
            if partner != default:
                missing = {}
                if not partner.phone and not rec._uses_carpenter_phone():
                    missing['phone'] = rec.customer_phone
                if not partner.contact_address and rec.customer_address:
                    missing['street'] = rec.customer_address
                if missing:
                    partner.write(missing)

    def action_create_partner(self):
        self._lock()
        self._assert_editable()
        self._register_contacts()
        return True

    def action_confirm(self):
        if not self.env.user.has_group('meb.group_meb_manager'):
            raise AccessError(_('Only MEB Admins can confirm bookings.'))
        self._lock()
        if self.state != 'draft':
            raise UserError(_('Only draft bookings can be confirmed.'))
        self._register_contacts()
        self._sync_sheet_summary()
        if not self.partner_id or not self.billing_partner_id or not self.line_ids:
            raise UserError(_('Choose or create a customer and add at least one cutting row.'))
        if self.legacy_sheet_billing and any(not row.customer_supplied and row.qty <= 0 for row in self.sheet_summary_ids):
            raise UserError(_('Enter a positive quantity for every billable sheet summary.'))
        if not self.legacy_sheet_billing and self.sheet_service_rate and not self.sheet_service_qty:
            raise UserError(_('Enter the number of sheets processed before charging a price per sheet.'))
        if self.discount_amount > self.amount_total:
            raise UserError(_('Discount cannot exceed the total.'))
        if not self.user_id:
            self.user_id = self.env.user
        self._set_state('confirmed')
        self.env['meb.booking.inventory'].sudo().create([
            {'booking_id': self.id, 'sheet_product_id': plan['product_id'],
             'planned_qty': plan['sheet_count'], 'received_qty': plan['sheet_count']}
            for plan in self.cutting_layout or [] if plan['sheet_count']
        ])
        return {'type': 'ir.actions.act_window_close'} if self.env.context.get('meb_job_form') and not self.env.context.get('meb_inline_job') else True

    def _price_items(self):
        self.ensure_one()
        items = []
        if self.edging_qty:
            items.append(('edging', self.edging_product_id, self.edging_product_id.display_name, self.edging_qty, self.edging_rate))
        if self.legacy_sheet_billing:
            for row in self.sheet_summary_ids.filtered(lambda m: not m.customer_supplied):
                items.append(('sheet', row.sheet_product_id, row.sheet_product_id.display_name, row.qty, row.rate))
        elif self.sheet_service_qty and self.sheet_service_rate:
            items.append(('sheet', self.env.ref('meb.product_workshop_service'), _('Sheet Cutting Service'),
                          self.sheet_service_qty, self.sheet_service_rate))
        for row in self.charge_line_ids:
            items.append(('charge', row.product_id, row.name or row.product_id.display_name, row.qty, row.rate))
        if self.discount_amount:
            product = self.company_id.meb_discount_product_id or self.env.ref('meb.product_discount')
            items.append(('discount', product, _('Booking Discount'), 1, -self.discount_amount))
        return items

    def _commercial_hash(self):
        self.ensure_one()
        data = {'partner': self.billing_partner_id.id, 'currency': self.currency_id.id,
            'delivery': str(self.delivery_date), 'pricelist': self.pricelist_id.id,
            'items': [(kind, p.id, label, qty, rate) for kind, p, label, qty, rate in self._price_items()],
            'panels': [(l.panel_name, l.length_mm, l.width_mm, l.qty, l.edge_l1, l.edge_l2, l.edge_w1, l.edge_w2, l.sheet_product_id.id)
                       for l in self.line_ids.sorted(lambda l: (l.sequence, l.id))]}
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    def _compute_outdated(self):
        for rec in self:
            rec.sale_order_outdated = bool(rec.sale_order_id and
                (rec.sale_sync_hash != rec._commercial_hash() or not rec._sale_matches()))

    def _sale_matches(self):
        self.ensure_one()
        expected = sorted((kind, p.id, p.uom_id.id, round(qty, 6), self.currency_id.round(rate))
                          for kind, p, label, qty, rate in self._price_items())
        actual = sorted((l.meb_source, l.product_id.id, l.product_uom_id.id, round(l.product_uom_qty, 6),
                         self.currency_id.round(l.price_unit * (1 - l.discount / 100)))
                        for l in self.sale_order_id.order_line.filtered('meb_source'))
        return expected == actual and self.sale_order_id.partner_id == self.billing_partner_id

    def _sale_line_commands(self):
        self.ensure_one()
        commands = []
        for kind, product, label, qty, rate in self._price_items():
            if not product.sale_ok or product.invoice_policy != 'order':
                raise UserError(_('MEB requires saleable products invoiced on ordered quantities.'))
            if kind in ('edging', 'sheet'):
                unit = self.env.ref('uom.product_uom_foot' if kind == 'edging' else 'uom.product_uom_unit')
                if product.uom_id != unit:
                    raise UserError(_('Set the unit of "%(product)s" to %(unit)s in MEB Configuration before billing.',
                                      product=product.display_name, unit=unit.display_name))
            taxes = self.sale_order_id.fiscal_position_id.map_tax(product.taxes_id.filtered(lambda t: t.company_id == self.company_id))
            if any(t.price_include for t in taxes):
                raise UserError(_('MEB rates exclude taxes. Configure tax-exclusive sales taxes for these products.'))
            commands.append(Command.create({'product_id': product.id, 'name': label, 'meb_source': kind,
                'product_uom_qty': qty, 'price_unit': rate, 'tax_ids': [Command.set(taxes.ids)]}))
        return commands

    def action_create_sale_order(self):
        self._lock()
        if self.sale_order_id:
            return self.action_view_sale_order()
        if self.state != 'confirmed':
            raise UserError(_('Confirm the booking first.'))
        self._sync_sheet_summary()
        vals = {'partner_id': self.billing_partner_id.id, 'company_id': self.company_id.id, 'origin': self.name,
                'meb_booking_id': self.id, 'client_order_ref': self.name, 'commitment_date': self.delivery_date}
        if self.pricelist_id:
            vals['pricelist_id'] = self.pricelist_id.id
        order = self.env['sale.order'].with_company(self.company_id).create(vals)
        super().write({'sale_order_id': order.id})
        order.order_line = self._sale_line_commands()
        super().write({'sale_sync_hash': self._commercial_hash()})
        self._set_state('ordered')
        if self.company_id.meb_auto_confirm_so:
            order.action_confirm()
        return self.action_view_sale_order()

    def action_update_sale_order(self):
        self._lock()
        if self.state != 'ordered' or self.sale_order_id.state not in ('draft', 'sent'):
            raise UserError(_('Only a draft or sent quotation can be updated.'))
        self._sync_sheet_summary()
        order = self.sale_order_id
        order.write({'partner_id': self.billing_partner_id.id, 'commitment_date': self.delivery_date,
                     **({'pricelist_id': self.pricelist_id.id} if self.pricelist_id else {})})
        order.order_line.filtered('meb_source').unlink()
        order.write({'order_line': self._sale_line_commands()})
        super().write({'sale_sync_hash': self._commercial_hash()})
        return self.action_view_sale_order()

    def action_create_invoice(self):
        self._lock()
        if self.invoice_ids.filtered(lambda m: m.state != 'cancel'):
            return self.action_view_invoices()
        if self.state == 'confirmed' and not self.sale_order_id:
            self.action_create_sale_order()
        if self.state != 'ordered':
            raise UserError(_('Confirm the booking before invoicing.'))
        if self.sale_order_outdated:
            raise UserError(_('Sales Order is out of date. Update SO before invoicing.'))
        if self.sale_order_id.state in ('draft', 'sent'):
            self.sale_order_id.action_confirm()
        invoices = self.sale_order_id._create_invoices()
        # Non-MEB lines belong to the SO and are deliberately preserved; validate the MEB subset.
        for invoice in invoices:
            meb_lines = invoice.invoice_line_ids.filtered(lambda l: any(l.sale_line_ids.mapped('meb_source')))
            if not self.currency_id.is_zero(sum(meb_lines.mapped('price_subtotal')) - self.amount_net):
                raise UserError(_('Invoice untaxed MEB amount differs from the booking. Check taxes and rounding.'))
        self._set_state('invoiced')
        return self.action_view_invoices()

    def action_register_advance(self):
        self.ensure_one()
        if self.project_id and not self.env.context.get('meb_job_form'):
            action = self.project_id.action_receive_payment()
            action['context']['meb_order_payment'] = True
            return action
        if self.state not in ('confirmed', 'ordered', 'invoiced'):
            raise UserError(_('Advances require a confirmed active booking.'))
        return {'type': 'ir.actions.act_window', 'name': _('Receive Payment'), 'res_model': 'meb.advance',
                'view_mode': 'form', 'target': 'new', 'context': {'default_booking_id': self.id, 'default_project_id': False, 'default_paid_by_id': self.billing_partner_id.id}}

    def action_complete_work(self):
        self._lock()
        if self.state not in ('confirmed', 'ordered', 'invoiced', 'done'):
            raise UserError(_('Confirm the booking before completing work.'))
        self.inventory_ids._consume_for_booking()
        super().write({'work_done': True})
        return True

    def action_done(self):
        self._lock()
        invoices = self.invoice_ids.filtered(lambda i: i.state != 'cancel')
        if self.state != 'invoiced' or not invoices or any(i.state != 'posted' or i.payment_state == 'reversed' for i in invoices):
            raise UserError(_('Post all active invoices before completing the booking.'))
        self._reconcile_advances()
        if any(not i.currency_id.is_zero(i.amount_residual) for i in invoices):
            raise UserError(_('Settle all invoice balances before marking the booking done.'))
        self.inventory_ids._consume_for_booking()
        super().write({'work_done': True})
        self._set_state('done')
        return True

    def action_cancel(self):
        self.ensure_one()
        if not self.env.user.has_group('meb.group_meb_manager'):
            raise AccessError(_('Only MEB managers may cancel bookings.'))
        return {'type': 'ir.actions.act_window', 'name': _('Cancel Booking'), 'res_model': 'meb.cancel',
                'view_mode': 'form', 'target': 'new', 'context': {'default_booking_id': self.id}}

    def _cancel(self, reason):
        self._lock()
        if not self.env.user.has_group('meb.group_meb_manager'):
            raise AccessError(_('Only MEB managers may cancel bookings.'))
        if not reason.strip() or self.state in ('cancel', 'done'):
            raise UserError(_('Provide a reason for an active, uncompleted booking.'))
        if self.invoice_ids.filtered(lambda m: m.state == 'posted' and m.move_type == 'out_invoice' and m.payment_state != 'reversed') or self.payment_ids.filtered(lambda p: p.state not in ('draft', 'canceled', 'rejected')):
            raise UserError(_('Reverse posted invoices and cancel or reverse payments in Accounting before cancellation.'))
        self.invoice_ids.filtered(lambda m: m.state == 'draft').button_cancel()
        if self.sale_order_id and self.sale_order_id.state != 'cancel':
            self.sale_order_id._action_cancel()
        super().write({'cancel_reason': reason.strip()})
        self._set_state('cancel')
        return True

    def action_reset_draft(self):
        self._lock()
        if not self.env.user.has_group('meb.group_meb_manager'):
            raise AccessError(_('Only MEB managers may reset bookings.'))
        if self.state not in ('cancel', 'confirmed') or self.sale_order_id or self.invoice_ids or self.payment_ids:
            raise UserError(_('Reset requires a cancelled or confirmed booking without commercial history. Duplicate a historical booking instead.'))
        if self.inventory_ids:
            self.inventory_ids._remove_unreceived_for_reset()
        self._set_state('draft')
        return True

    def _reconcile_advances(self):
        for rec in self:
            invoices = rec.invoice_ids.filtered(lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
            payments = rec.payment_ids.filtered(lambda p: p.state in ('paid', 'reconciled') and p.move_id.state == 'posted')
            lines = (invoices.line_ids | payments.move_id.line_ids).filtered(lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
            for account in lines.account_id:
                subset = lines.filtered(lambda l: l.account_id == account)
                if any(l.balance > 0 for l in subset) and any(l.balance < 0 for l in subset):
                    subset.reconcile()

    def action_view_sale_order(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'sale.order', 'res_id': self.sale_order_id.id, 'view_mode': 'form'}

    def action_view_booking(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': self.name,
                'res_model': self._name, 'res_id': self.id, 'view_mode': 'form'}

    def action_view_project(self):
        self.ensure_one()
        self.check_access('read')
        return self.project_id.action_view_project()

    def action_open_order(self):
        self.ensure_one()
        self.check_access('read')
        booking = self.project_id.main_booking_id or self
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': booking.id,
                'views': [(False, 'form')], 'target': 'current',
                'context': {**self.env.context, 'meb_job_form': False}}

    def action_add_job(self):
        self.ensure_one()
        if not self.project_id:
            self.action_continue_as_project()
        action = self.project_id.action_add_booking()
        action.update(name=_('Job %s', len(self.project_id.booking_ids) + 1), target='new')
        action['context'].update(meb_job_form=True, default_edging_product_id=self.edging_product_id.id)
        return action

    def action_add_job_inline(self):
        self.ensure_one()
        if not self.env.user.has_group('meb.group_meb_manager'):
            raise AccessError(_('Only MEB Admins can add jobs.'))
        if self.is_job:
            raise UserError(_('Add jobs from the booking overview.'))
        if not self.project_id:
            self.action_continue_as_project()
        project = self.project_id
        project._assert_open()
        values = project._booking_defaults()
        values.update({
            'project_id': project.id,
            'job_detail': _('Job %s', len(project.booking_ids) + 1),
            'size_unit': self.size_unit,
            'edging_product_id': self.edging_product_id.id,
            'edging_allowance_mm': self.edging_allowance_mm,
            'edging_round_ft': self.edging_round_ft,
            'sheet_waste_pct': self.sheet_waste_pct,
            'cutting_kerf_mm': self.cutting_kerf_mm,
            'legacy_sheet_billing': self.legacy_sheet_billing,
            'sheet_service_rate': self.sheet_service_rate,
            'source': 'backend',
            'user_id': self.env.user.id,
        })
        return self.env['meb.customer.booking.form'].create(values).id

    def action_edit_job(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'views': [(False, 'form')], 'target': 'new',
                'context': {**self.env.context, 'meb_job_form': True}}

    def action_complete_order(self):
        return self.project_id.action_complete_work()

    def action_close_order(self):
        return self.project_id.action_close()

    def action_reopen_order(self):
        return self.project_id.action_reopen()

    def action_continue_as_project(self):
        self._lock()
        if self.project_id:
            return self.project_id.action_view_project()
        if self.state == 'cancel' or not self.partner_id or not self.carpenter_id:
            raise UserError(_('Choose a customer and carpenter on a booking that is not cancelled before continuing it as a project.'))
        project = self.env['meb.project'].create({
            'title': self.job_detail or self.name, 'company_id': self.company_id.id,
            'partner_id': self.partner_id.id, 'carpenter_id': self.carpenter_id.id,
            'bill_to': self.bill_to, 'start_date': self.order_date,
        })
        # Linking history is allowed here without reopening or repricing the booking.
        super().write({'project_id': project.id})
        return project.action_view_project()

    def action_view_invoices(self):
        self.ensure_one()
        jobs = self._print_jobs() if not self.is_job else self
        return {'type': 'ir.actions.act_window', 'name': _('Invoices'), 'res_model': 'account.move', 'view_mode': 'list,form', 'domain': [('id', 'in', jobs.invoice_ids.ids)]}

    def action_view_payments(self):
        self.ensure_one()
        jobs = self._print_jobs() if not self.is_job else self
        return {'type': 'ir.actions.act_window', 'name': _('Payments'), 'res_model': 'account.payment', 'view_mode': 'list,form', 'domain': [('id', 'in', jobs.payment_ids.ids)]}

    def action_view_attachments(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Attachments'), 'res_model': 'ir.attachment', 'view_mode': 'list,form', 'domain': [('id', 'in', self.attachment_ids.ids)]}

    def action_print_cutlist(self):
        if not self.env.user.has_group('meb.group_meb_manager'):
            raise AccessError(_('Only MEB Admins can print cutting lists.'))
        jobs = self._print_jobs()
        jobs._workshop_plans()
        return self.env.ref('meb.report_cutlist').report_action(jobs, config=False)

    def action_print_job_cutlist(self):
        self.ensure_one()
        if not self.env.user.has_group('meb.group_meb_manager'):
            raise AccessError(_('Only MEB Admins can print cutting lists.'))
        self.check_access('read')
        self._workshop_plans()
        return self.env.ref('meb.report_cutlist').report_action(self, config=False)

    def _print_jobs(self):
        if self.env.context.get('meb_job_form'):
            return self
        jobs = self.browse()
        for booking in self:
            jobs |= booking.project_id.booking_ids or booking
        return jobs.filtered(lambda job: job.state != 'cancel').sorted('id')

    def _workshop_plans(self):
        plans = []
        for booking in self:
            for plan in booking.cutting_plan or []:
                if plan['missing_dimensions'] or plan['too_large'] or plan['unplaced']:
                    raise UserError(_('Complete the sheet dimensions and ensure every piece fits before printing. '
                                      'Split jobs larger than 2,000 pieces per sheet type into smaller jobs.'))
                plans.append(plan)
        return plans

    def action_print_booking(self):
        if not self.env.user.has_group('meb.group_meb_manager'):
            raise AccessError(_('Only MEB Admins can print booking receipts.'))
        orders = self.mapped(lambda job: job.project_id.main_booking_id or job)
        return self.env.ref('meb.report_booking').report_action(orders, config=False)

    def action_print_job_receipt(self):
        if not self.env.user.has_group('meb.group_meb_manager'):
            raise AccessError(_('Only MEB Admins can print job receipts.'))
        return self.env.ref('meb.report_job_receipt').report_action(self, config=False)

    def action_export_csv(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': '/meb/booking/%s/export' % self.id, 'target': 'self'}

    def _csv_data(self):
        self.ensure_one()
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        jobs = self._print_jobs()
        prefix = ['Job'] if len(jobs) > 1 else []
        writer.writerow(prefix + ['Serial', 'Panel', 'Length mm', 'Width mm', 'Length in', 'Width in', 'Quantity', 'L1', 'L2', 'W1', 'W2', 'Edging in', 'Edging ft', 'Sheet'])
        def safe(value):
            value = str(value or '')
            return "'" + value if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else value
        for job in jobs:
            for serial, line in enumerate(job.line_ids.sorted(lambda l: (l.sequence, l.id)), 1):
                writer.writerow(([f'Job {job.job_number}'] if prefix else []) +
                    [serial, safe(line.panel_name), line.length_mm, line.width_mm, line.length_in, line.width_in, line.qty,
                     line.edge_l1, line.edge_l2, line.edge_w1, line.edge_w2, line.edging_in, line.edging_ft, safe(line.sheet_product_id.display_name)])
        return '\ufeff' + output.getvalue()


class EditableChild(models.AbstractModel):
    _name = 'meb.editable.child'
    _description = 'MEB Guarded Booking Line'
    _check_company_auto = True

    booking_id = fields.Many2one('meb.customer.booking.form', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='booking_id.company_id', store=True, precompute=True)
    currency_id = fields.Many2one(related='booking_id.currency_id')

    @api.model_create_multi
    def create(self, vals_list):
        parents = self.env['meb.customer.booking.form'].browse({v['booking_id'] for v in vals_list})
        parents._assert_editable()
        companies = {parent.id: parent.company_id.id for parent in parents}
        for vals in vals_list:
            # Related company is authoritative even if the browser or a stale
            # default_company_id supplied a different value during line entry.
            vals['company_id'] = companies[vals['booking_id']]
        return super().create(vals_list)

    def write(self, vals):
        self.booking_id._assert_editable()
        if 'company_id' in vals and any(rec.booking_id.company_id.id != vals['company_id'] for rec in self):
            raise ValidationError(_('Line company must match the booking company.'))
        if 'booking_id' in vals and any(r.booking_id.id != vals['booking_id'] for r in self):
            raise UserError(_('Rows cannot be moved between bookings.'))
        return super().write(vals)

    def unlink(self):
        self.booking_id._assert_editable()
        return super().unlink()


class CuttingLine(models.Model):
    _name = 'meb.customer.booking.form.line'
    _inherit = 'meb.editable.child'
    _description = 'MEB Cutting Panel'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    serial_no = fields.Integer(compute='_compute_serial')
    panel_name = fields.Char(string='Input Panel')
    sheet_product_id = fields.Many2one('product.product', required=True, check_company=True, domain="[('meb_product_kind', '=', 'sheet')]")
    length = fields.Float(required=True, digits=(16, 6))
    width = fields.Float(required=True, digits=(16, 6))
    length_mm = fields.Float(compute='_compute_mm', inverse='_inverse_length_mm', store=True, digits=(12, 3))
    width_mm = fields.Float(compute='_compute_mm', inverse='_inverse_width_mm', store=True, digits=(12, 3))
    length_in = fields.Float(compute='_compute_inches', inverse='_inverse_length', store=True, digits=(12, 3))
    width_in = fields.Float(compute='_compute_inches', inverse='_inverse_width', store=True, digits=(12, 3))
    length_cm = fields.Float(compute='_compute_centimetres', inverse='_inverse_length_cm', store=True, digits=(12, 3))
    width_cm = fields.Float(compute='_compute_centimetres', inverse='_inverse_width_cm', store=True, digits=(12, 3))
    qty = fields.Integer(default=1, required=True)
    edge_l1 = fields.Boolean(string='L1', default=True)
    edge_l2 = fields.Boolean(string='L2', default=True)
    edge_w1 = fields.Boolean(string='W1', default=True)
    edge_w2 = fields.Boolean(string='W2', default=True)
    edge_count = fields.Integer(compute='_compute_dimensions', store=True)
    edging_mm = fields.Float(compute='_compute_dimensions', store=True, digits=(16, 3))
    edging_in = fields.Float(compute='_compute_dimensions', store=True, digits=(16, 2))
    edging_ft = fields.Float(compute='_compute_dimensions', store=True, digits=(16, 2))
    area_mm2 = fields.Float(compute='_compute_dimensions', store=True)
    area_sqft = fields.Float(compute='_compute_dimensions', store=True)
    oversized = fields.Boolean(compute='_compute_oversized')
    order_date = fields.Date(related='booking_id.order_date', store=True)
    cutting_list_type_id = fields.Many2one(related='booking_id.cutting_list_type_id', store=True)

    @api.depends('booking_id.line_ids.sequence')
    def _compute_serial(self):
        for parent in self.booking_id:
            for serial, line in enumerate(parent.line_ids.sorted('sequence'), 1):
                line.serial_no = serial

    @api.depends('length', 'width', 'booking_id.size_unit')
    def _compute_mm(self):
        for line in self:
            line.length_mm = to_mm(line.length, line.booking_id.size_unit or 'inch')
            line.width_mm = to_mm(line.width, line.booking_id.size_unit or 'inch')

    def _inverse_length_mm(self):
        for line in self:
            if line.length_mm != to_mm(line.length, line.booking_id.size_unit):
                line.length = line.length_mm / to_mm(1, line.booking_id.size_unit)

    def _inverse_width_mm(self):
        for line in self:
            if line.width_mm != to_mm(line.width, line.booking_id.size_unit):
                line.width = line.width_mm / to_mm(1, line.booking_id.size_unit)

    @api.onchange('length_mm')
    def _onchange_length_mm(self):
        self._inverse_length_mm()

    @api.onchange('width_mm')
    def _onchange_width_mm(self):
        self._inverse_width_mm()

    @api.depends('length_mm', 'width_mm')
    def _compute_inches(self):
        for line in self:
            line.length_in = from_mm(line.length_mm)
            line.width_in = from_mm(line.width_mm)

    def _inverse_length(self):
        for line in self:
            # Do not feed rounded display conversions back into the carpenter's input.
            if line.length_in != from_mm(to_mm(line.length, line.booking_id.size_unit)):
                line.length = to_mm(line.length_in) / to_mm(1, line.booking_id.size_unit)

    def _inverse_width(self):
        for line in self:
            if line.width_in != from_mm(to_mm(line.width, line.booking_id.size_unit)):
                line.width = to_mm(line.width_in) / to_mm(1, line.booking_id.size_unit)

    @api.depends('length_mm', 'width_mm')
    def _compute_centimetres(self):
        for line in self:
            line.length_cm = from_mm(line.length_mm, 'cm')
            line.width_cm = from_mm(line.width_mm, 'cm')

    def _inverse_length_cm(self):
        for line in self:
            if line.length_cm != from_mm(to_mm(line.length, line.booking_id.size_unit), 'cm'):
                line.length = to_mm(line.length_cm, 'cm') / to_mm(1, line.booking_id.size_unit)

    def _inverse_width_cm(self):
        for line in self:
            if line.width_cm != from_mm(to_mm(line.width, line.booking_id.size_unit), 'cm'):
                line.width = to_mm(line.width_cm, 'cm') / to_mm(1, line.booking_id.size_unit)

    @api.onchange('length_in')
    def _onchange_length_in(self):
        if self.length_in != from_mm(self.length_mm):
            self._inverse_length()

    @api.onchange('width_in')
    def _onchange_width_in(self):
        if self.width_in != from_mm(self.width_mm):
            self._inverse_width()

    @api.onchange('length_cm')
    def _onchange_length_cm(self):
        if self.length_cm != from_mm(self.length_mm, 'cm'):
            self._inverse_length_cm()

    @api.onchange('width_cm')
    def _onchange_width_cm(self):
        if self.width_cm != from_mm(self.width_mm, 'cm'):
            self._inverse_width_cm()

    @api.depends('length_mm', 'width_mm', 'qty', 'edge_l1', 'edge_l2', 'edge_w1', 'edge_w2', 'booking_id.edging_allowance_mm')
    def _compute_dimensions(self):
        for line in self:
            if line.length_mm > 0 and line.width_mm > 0 and line.qty > 0:
                values = panel(line.length_mm, line.width_mm, line.qty,
                    [line.edge_l1, line.edge_l2, line.edge_w1, line.edge_w2], line.booking_id.edging_allowance_mm)
            else:
                values = dict.fromkeys(['edging_mm', 'edging_in', 'edging_ft', 'area_mm2', 'area_sqft', 'edge_count'], 0)
            for key, value in values.items():
                line[key] = value

    @api.depends('length_mm', 'width_mm', 'sheet_product_id.meb_sheet_length_mm', 'sheet_product_id.meb_sheet_width_mm')
    def _compute_oversized(self):
        for line in self:
            a, b = sorted([line.length_mm, line.width_mm])
            x, y = sorted([line.sheet_product_id.meb_sheet_length_mm, line.sheet_product_id.meb_sheet_width_mm])
            line.oversized = bool(x and y and (a > x or b > y))

    @api.onchange('length_mm', 'width_mm', 'sheet_product_id')
    def _onchange_oversized(self):
        if any(self.mapped('oversized')):
            return {'warning': {'title': _('Panel exceeds sheet size'), 'message': _('The area estimate does not guarantee that these panels fit. Review sheet dimensions manually.')}}

    @api.constrains('length', 'width', 'length_mm', 'width_mm', 'qty', 'sheet_product_id')
    def _check_panel(self):
        for line in self:
            if any(not math.isfinite(v) or not 0 < v <= line.company_id.meb_max_panel_mm for v in (line.length_mm, line.width_mm)) or not 1 <= line.qty <= 9999:
                raise ValidationError(_('Dimensions exceed the company limit or quantity is outside 1–9999.'))
            if line.sheet_product_id.meb_product_kind != 'sheet':
                raise ValidationError(_('Select a sheet product.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            unit = self.env['meb.customer.booking.form'].browse(vals['booking_id']).size_unit
            for dimension in ('length', 'width'):
                key = dimension + '_mm'
                if key not in vals:
                    if dimension + '_in' in vals:
                        vals[key] = to_mm(vals[dimension + '_in'])
                    elif dimension + '_cm' in vals:
                        vals[key] = to_mm(vals[dimension + '_cm'], 'cm')
                if key in vals:
                    vals[key] = rounded(vals[key], 3)
                    vals.setdefault(dimension, vals[key] / to_mm(1, unit))
        rows = super().create(vals_list)
        rows.booking_id._sync_sheet_summary()
        return rows

    def write(self, vals):
        for key in ('length_mm', 'width_mm'):
            if key in vals:
                vals[key] = rounded(vals[key], 3)
        result = super().write(vals)
        self.booking_id._sync_sheet_summary()
        return result

    def unlink(self):
        parents = self.booking_id
        result = super().unlink()
        parents._sync_sheet_summary()
        return result


class SheetSummary(models.Model):
    _name = 'meb.booking.sheet.summary'
    _inherit = 'meb.editable.child'
    _description = 'MEB Sheet Estimate'

    sheet_product_id = fields.Many2one('product.product', required=True, check_company=True, domain="[('meb_product_kind', '=', 'sheet')]")
    customer_supplied = fields.Boolean()
    panel_area_sqft = fields.Float(compute='_compute_qty', store=True)
    suggested_qty = fields.Float(compute='_compute_qty', store=True)
    qty = fields.Float(compute='_compute_qty', store=True, readonly=False)
    qty_overridden = fields.Boolean(copy=True)
    rate = fields.Monetary(compute='_compute_rate', store=True, readonly=False)
    amount = fields.Monetary(compute='_compute_amount', store=True)
    missing_dimensions = fields.Boolean(compute='_compute_qty', store=True)
    layout_qty = fields.Integer(compute='_compute_qty', store=True, string='Cutting Plan Sheets')
    _unique_sheet = models.Constraint('UNIQUE(booking_id, sheet_product_id)', 'Duplicate sheet estimate.')

    @api.depends('booking_id.line_ids.area_mm2', 'booking_id.line_ids.area_sqft',
                 'booking_id.line_ids.length_mm', 'booking_id.line_ids.width_mm', 'booking_id.line_ids.qty',
                 'booking_id.line_ids.sheet_product_id', 'booking_id.sheet_waste_pct', 'booking_id.cutting_kerf_mm',
                 'sheet_product_id.meb_sheet_length_mm', 'sheet_product_id.meb_sheet_width_mm',
                 'sheet_product_id.meb_allow_rotation', 'qty_overridden')
    def _compute_qty(self):
        for rec in self:
            lines = rec.booking_id.line_ids.filtered(lambda l: l.sheet_product_id == rec.sheet_product_id)
            rec.panel_area_sqft = sum(lines.mapped('area_sqft'))
            plan = next((p for p in (rec.booking_id.cutting_layout or []) if p['product_id'] == rec.sheet_product_id.id), {})
            rec.layout_qty = plan.get('sheet_count', 0)
            rec.suggested_qty = max(rec.layout_qty, sheets(sum(lines.mapped('area_mm2')), rec.sheet_product_id.meb_sheet_length_mm,
                                      rec.sheet_product_id.meb_sheet_width_mm, rec.booking_id.sheet_waste_pct))
            rec.missing_dimensions = not (rec.sheet_product_id.meb_sheet_length_mm and rec.sheet_product_id.meb_sheet_width_mm)
            if not rec.qty_overridden:
                rec.qty = rec.suggested_qty

    @api.depends('sheet_product_id', 'qty', 'booking_id.pricelist_id', 'booking_id.order_date', 'booking_id.company_id',
                 'booking_id.legacy_sheet_billing')
    def _compute_rate(self):
        for rec in self:
            rec.rate = rec.booking_id._price(rec.sheet_product_id, rec.qty or 1) if rec.booking_id.legacy_sheet_billing else 0

    @api.depends('qty', 'rate', 'customer_supplied')
    def _compute_amount(self):
        for rec in self:
            rec.amount = 0 if rec.customer_supplied else rec.currency_id.round(rec.qty * rec.rate)

    def write(self, vals):
        if 'qty' in vals and 'qty_overridden' not in vals:
            vals['qty_overridden'] = True
        return super().write(vals)

    @api.constrains('qty', 'rate', 'sheet_product_id')
    def _check_values(self):
        for rec in self:
            if any(not math.isfinite(v) or v < 0 for v in (rec.qty, rec.rate)) or rec.sheet_product_id.meb_product_kind != 'sheet':
                raise ValidationError(_('Choose a sheet product with non-negative quantity and rate.'))


class ChargeLine(models.Model):
    _name = 'meb.booking.charge.line'
    _inherit = 'meb.editable.child'
    _description = 'MEB Extra Charge'

    product_id = fields.Many2one('product.product', required=True, check_company=True,
        default=lambda s: s.env.ref('meb.product_workshop_service'), domain="[('meb_product_kind', '=', 'charge')]")
    code = fields.Char(related='product_id.default_code')
    name = fields.Char(required=True)
    qty = fields.Float(default=1)
    rate = fields.Monetary()
    amount = fields.Monetary(compute='_compute_amount', store=True)

    @api.onchange('product_id')
    def _onchange_product(self):
        if self.product_id != self.env.ref('meb.product_workshop_service'):
            self.name = self.product_id.display_name

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('product_id') and vals['product_id'] != self.env.ref('meb.product_workshop_service').id:
                product = self.env['product.product'].browse(vals['product_id'])
                vals.setdefault('name', product.display_name)
                vals.setdefault('rate', self.env['meb.customer.booking.form'].browse(vals['booking_id'])._price(product, vals.get('qty', 1)))
        return super().create(vals_list)

    @api.depends('qty', 'rate')
    def _compute_amount(self):
        for rec in self:
            rec.amount = rec.currency_id.round(rec.qty * rec.rate)

    @api.constrains('qty', 'rate', 'product_id', 'name')
    def _check_values(self):
        for rec in self:
            if (not (rec.name or '').strip() or not math.isfinite(rec.qty) or rec.qty <= 0 or not math.isfinite(rec.rate)
                    or rec.rate < 0 or rec.product_id.meb_product_kind != 'charge'):
                raise ValidationError(_('Enter an extra-charge description, a positive quantity and a non-negative unit price.'))


class RateLimit(models.Model):
    _name = 'meb.rate.limit'
    _description = 'MEB Public Submission Rate Bucket'

    key = fields.Char(required=True, index=True)
    company_id = fields.Many2one('res.company', required=True)
    count = fields.Integer(default=0)
    _key_unique = models.Constraint('UNIQUE(key)', 'Rate bucket must be unique.')

    @api.autovacuum
    def _gc_buckets(self):
        self.search([('create_date', '<', fields.Datetime.subtract(fields.Datetime.now(), days=2))]).unlink()
