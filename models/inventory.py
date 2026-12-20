from odoo import api, fields, models, _
from odoo.exceptions import UserError


class BookingInventory(models.Model):
    _name = 'meb.booking.inventory'
    _description = 'Customer Sheets Held for Booking'
    _order = 'id desc'
    _check_company_auto = True

    booking_id = fields.Many2one('meb.customer.booking.form', required=True, readonly=True,
        check_company=True, ondelete='restrict', index=True)
    company_id = fields.Many2one(related='booking_id.company_id', store=True, index=True)
    partner_id = fields.Many2one(related='booking_id.partner_id', store=True, string='Customer')
    sheet_product_id = fields.Many2one('product.product', required=True, readonly=True,
        check_company=True, domain="[('meb_product_kind', '=', 'sheet')]")
    planned_qty = fields.Integer(readonly=True, string='Planned Sheets')
    received_qty = fields.Integer(string='Accepted Sheets')
    consumed_qty = fields.Integer(readonly=True, copy=False, string='Consumed Sheets')
    on_hand_qty = fields.Integer(compute='_compute_on_hand', store=True, string='In Inventory')
    work_done = fields.Boolean(related='booking_id.work_done', store=True)

    _unique_booking_sheet = models.Constraint(
        'UNIQUE(booking_id, sheet_product_id)', 'A sheet type can only have one inventory row per booking.')

    @api.depends('received_qty', 'consumed_qty')
    def _compute_on_hand(self):
        for row in self:
            row.on_hand_qty = row.received_qty - row.consumed_qty

    @api.constrains('sheet_product_id', 'planned_qty', 'received_qty', 'consumed_qty')
    def _check_sheet_inventory(self):
        for row in self:
            if row.sheet_product_id.meb_product_kind != 'sheet':
                raise UserError(_('Only sheet products can be received into customer sheet inventory.'))
            if min(row.planned_qty, row.received_qty, row.consumed_qty) < 0:
                raise UserError(_('Sheet quantities cannot be negative.'))
            if row.consumed_qty > row.received_qty:
                raise UserError(_('Consumed sheets cannot exceed the accepted quantity.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            booking = self.env['meb.customer.booking.form'].browse(vals.get('booking_id')).exists()
            if not booking or booking.state != 'confirmed' or not self.env.su:
                raise UserError(_('Inventory rows are created automatically when a booking is confirmed.'))
        return super().create(vals_list)

    def write(self, vals):
        if vals.keys() - {'received_qty'}:
            raise UserError(_('Booking and planned inventory details cannot be changed.'))
        for row in self.sorted('id'):
            row.booking_id._lock()
            row.invalidate_recordset(['received_qty', 'consumed_qty', 'work_done'])
            if row.booking_id.state in ('draft', 'cancel', 'done') or row.booking_id.work_done:
                raise UserError(_('Customer sheets can only be accepted while booking work is active.'))
            quantity = vals.get('received_qty', row.received_qty)
            if isinstance(quantity, bool) or not isinstance(quantity, (int, float)) or int(quantity) != quantity:
                raise UserError(_('Accepted sheet quantities must be whole numbers.'))
            if quantity < row.consumed_qty:
                raise UserError(_('Accepted quantity cannot be less than sheets already consumed.'))
        return super().write(vals)

    def _consume_for_booking(self):
        rows = self.filtered(lambda row: row.consumed_qty != row.received_qty)
        for row in rows:
            super(BookingInventory, row).write({'consumed_qty': row.received_qty})

    def _remove_unreceived_for_reset(self):
        if any(self.mapped('received_qty')):
            raise UserError(_('Return or complete accepted customer sheets before resetting the booking.'))
        super(BookingInventory, self.sudo()).unlink()

    def unlink(self):
        raise UserError(_('Keep inventory rows as the booking material history.'))
