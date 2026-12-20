from odoo import fields, models


class Cancel(models.TransientModel):
    _name = 'meb.cancel'
    _description = 'Cancel MEB Booking'

    booking_id = fields.Many2one('meb.customer.booking.form', required=True, readonly=True)
    company_id = fields.Many2one(related='booking_id.company_id', store=True)
    reason = fields.Text(required=True)

    def action_cancel(self):
        self.ensure_one()
        self.booking_id._cancel(self.reason or '')
        return {'type': 'ir.actions.act_window_close'}
