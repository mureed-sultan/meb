from datetime import date
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class CustomerLedger(models.AbstractModel):
    _name = 'report.meb.customer_ledger_document'
    _description = 'MEB Customer Ledger'

    @api.model
    def _get_report_values(self, docids, data=None):
        if not (self.env.su or self.env.user.has_group('account.group_account_invoice')
                or self.env.user.has_group('account.group_account_readonly')):
            raise AccessError(_('Accounting access is required to print a complete customer ledger.'))
        data = data or {}
        today = fields.Date.context_today(self)
        try:
            date_from = fields.Date.to_date(data.get('date_from')) or date(today.year, 1, 1)
            date_to = fields.Date.to_date(data.get('date_to')) or today
            company = self.env['res.company'].browse(int(data.get('company_id') or self.env.company.id))
        except (ValueError, TypeError) as exc:
            raise ValidationError(_('Choose a valid company and date range.')) from exc
        if company not in self.env.companies:
            raise AccessError(_('Choose an active company.'))
        if date_from > date_to:
            raise ValidationError(_('From date must not be after To date.'))
        partner_ids = docids or data.get('partner_ids') or []
        if (not isinstance(partner_ids, (list, tuple)) or not partner_ids
                or any(type(partner_id) is not int or partner_id <= 0 for partner_id in partner_ids)):
            raise ValidationError(_('Choose a customer or carpenter before printing the ledger.'))
        partners = self.env['res.partner'].browse(partner_ids).exists()
        partners.check_access('read')
        if not partners:
            raise ValidationError(_('The selected customer or carpenter no longer exists.'))
        if data.get('basis', 'bookings') == 'bookings':
            bookings = self.env['meb.customer.booking.form'].search([
                ('company_id', '=', company.id),
                ('state', 'not in', ['draft', 'cancel']),
                ('order_date', '>=', date_from), ('order_date', '<=', date_to),
                '|', '|', ('partner_id', 'in', partners.ids), ('carpenter_id', 'in', partners.ids),
                ('billing_partner_id', 'in', partners.ids)])
            return {'doc_ids': partners.ids, 'doc_model': 'res.partner', 'docs': partners,
                    'company': company, 'date_from': date_from, 'date_to': date_to,
                    'basis': 'bookings', 'ledger_bookings': bookings}
        partners = partners.commercial_partner_id
        partners.check_access('read')
        lines_model = self.env['account.move.line']
        domain = [('company_id', '=', company.id), ('partner_id', 'in', partners.ids),
                  ('parent_state', '=', 'posted'), ('account_id.account_type', '=', 'asset_receivable')]
        openings = dict(lines_model._read_group(domain + [('date', '<', date_from)], ['partner_id'], ['balance:sum']))
        lines_by_partner = lines_model.search(
            domain + [('date', '>=', date_from), ('date', '<=', date_to)], order='date, id').grouped('partner_id')
        statements = []
        for partner in partners:
            opening = openings.get(partner, 0)
            lines = lines_by_partner.get(partner, lines_model)
            entries = {}
            for line in lines:
                entry = entries.setdefault(line.move_id.id, {'move': line.move_id, 'date': line.date,
                    'narration': line.move_id.ref or line.name or '', 'debit': 0, 'credit': 0})
                entry['debit'] += line.debit
                entry['credit'] += line.credit
            balance = opening
            for entry in entries.values():
                balance = company.currency_id.round(balance + entry['debit'] - entry['credit'])
                entry['balance'] = balance
            statements.append({'partner': partner, 'opening': opening, 'entries': list(entries.values()),
                'debit': sum(e['debit'] for e in entries.values()), 'credit': sum(e['credit'] for e in entries.values()),
                'closing': balance})
        return {'doc_ids': partners.ids, 'doc_model': 'res.partner', 'docs': partners, 'statements': statements,
                'company': company, 'date_from': date_from, 'date_to': date_to, 'basis': 'posted'}
