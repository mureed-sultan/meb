from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import file_open
from odoo.tools.image import image_data_uri


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    meb_booking_id = fields.Many2one('meb.customer.booking.form', readonly=True, copy=False, index=True, check_company=True)
    _meb_unique = models.Constraint('UNIQUE(meb_booking_id)', 'Only one sales order is permitted per MEB booking.')

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        vals['meb_booking_id'] = self.meb_booking_id.id
        return vals

    def _create_invoices(self, *args, **kwargs):
        for booking in self.meb_booking_id:
            booking._lock()
            if booking.state not in ('ordered', 'invoiced') or booking.sale_order_outdated:
                raise UserError(_('MEB booking is not ready for invoicing. Update its sales order first.'))
            if booking.invoice_ids.filtered(lambda i: i.state != 'cancel'):
                raise UserError(_('An invoice already exists for this MEB booking. Open it instead.'))
            if not booking._sale_matches():
                raise UserError(_('MEB sales lines differ from the booking. Update SO before invoicing.'))
        invoices = super()._create_invoices(*args, **kwargs)
        for booking in self.meb_booking_id:
            booking._set_state('invoiced')
        return invoices

    def write(self, vals):
        if 'meb_booking_id' in vals and any(o.meb_booking_id and o.meb_booking_id.id != vals['meb_booking_id'] for o in self):
            raise ValidationError(_('The MEB booking link cannot be reassigned.'))
        return super().write(vals)

    def action_view_meb_booking(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'meb.customer.booking.form', 'res_id': self.meb_booking_id.id, 'view_mode': 'form'}

    def unlink(self):
        if self.meb_booking_id:
            raise UserError(_('Keep MEB sales orders as commercial history. Cancel them through the booking workflow.'))
        return super().unlink()


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    meb_source = fields.Selection([('edging', 'Edging'), ('sheet', 'Sheet'), ('charge', 'Charge'), ('discount', 'Discount')], copy=False, index=True)

    def _prepare_invoice_line(self, **optional_values):
        vals = super()._prepare_invoice_line(**optional_values)
        booking = self.order_id.meb_booking_id
        if booking and self.product_id == self.env.ref('meb.product_workshop_service') and self.meb_source in ('sheet', 'charge'):
            product = self.product_id.with_company(booking.company_id)
            fiscal_position = self.order_id.fiscal_position_id
            if not product.product_tmpl_id.get_product_accounts(fiscal_position)['income']:
                account = booking.edging_product_id.with_company(booking.company_id).product_tmpl_id.get_product_accounts(fiscal_position)['income']
                if not account:
                    raise UserError(_('Configure the workshop or edging service income account once before invoicing.'))
                vals['account_id'] = account.id
        return vals


class AccountMove(models.Model):
    _inherit = 'account.move'

    meb_booking_id = fields.Many2one('meb.customer.booking.form', readonly=True, copy=False, index=True, check_company=True)
    _meb_active_invoice_unique = models.UniqueIndex(
        "(meb_booking_id) WHERE meb_booking_id IS NOT NULL AND move_type = 'out_invoice' AND state != 'cancel'",
        'An active customer invoice already exists for this booking.')

    def action_post(self):
        result = super().action_post()
        self.meb_booking_id._reconcile_advances()
        return result


class AccountMoveSend(models.AbstractModel):
    _inherit = 'account.move.send'

    @api.model
    def _get_default_pdf_report_id(self, move):
        if move.meb_booking_id and move.move_type == 'out_invoice':
            return self.env.ref('meb.report_invoice')
        return super()._get_default_pdf_report_id(move)


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    @api.model
    def _meb_logo_data_uri(self):
        with file_open('meb/static/description/report_logo.png', 'rb') as logo:
            return image_data_uri(logo.read())

    def _render_qweb_pdf_prepare_streams(self, report_ref, data, res_ids=None):
        report = self._get_report(report_ref)
        if res_ids and report.report_name in ('account.report_invoice', 'account.report_invoice_with_payments'):
            invoices = self.env['account.move'].browse(res_ids)
            if all(move.meb_booking_id and move.move_type == 'out_invoice' for move in invoices):
                report_ref = 'meb.report_invoice'
        return super()._render_qweb_pdf_prepare_streams(report_ref, data, res_ids=res_ids)


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    meb_booking_id = fields.Many2one('meb.customer.booking.form', readonly=True, copy=False, index=True, check_company=True)
    meb_paid_by_id = fields.Many2one('res.partner', string='Paid By', check_company=True, copy=False)

    def action_post(self):
        for booking in self.meb_booking_id.sorted('id'):
            booking._lock()
        result = super().action_post()
        for booking in self.filtered(lambda p: p.meb_booking_id and p.state in ('paid', 'reconciled') and p.move_id.state == 'posted').meb_booking_id:
            booking.action_create_invoice()
            booking._reconcile_advances()
        return result

    def write(self, vals):
        if 'meb_booking_id' in vals and any(p.meb_booking_id and p.meb_booking_id.id != vals['meb_booking_id'] for p in self):
            raise ValidationError(_('The booking link on an advance cannot be reassigned.'))
        return super().write(vals)

    @api.constrains('meb_booking_id', 'partner_id', 'currency_id', 'payment_type', 'partner_type')
    def _check_meb_payment(self):
        for payment in self.filtered('meb_booking_id'):
            booking = payment.meb_booking_id
            if (payment.partner_id != booking.billing_partner_id or payment.currency_id != booking.currency_id
                    or payment.payment_type != 'inbound' or payment.partner_type != 'customer'):
                raise ValidationError(_('A booking receipt must be an inbound customer payment in its company currency for the billed contact.'))
