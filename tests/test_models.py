from pathlib import Path
import ast
import runpy
from unittest.mock import patch
from lxml import html as html_parser
from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.base.models.ir_actions_report import IrActionsReport
from ..models.meb_calc import to_mm
from ..models import booking as booking_model


@tagged('post_install', '-at_install', 'meb')
class TestMeb(AccountTestInvoicingCommon):
    @classmethod
    def get_default_groups(cls):
        return super().get_default_groups() | cls.quick_ref('meb.group_meb_manager') | cls.quick_ref('base.group_system')

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.kind = cls.env['meb.cutting.list.type'].create({'name': 'Test Wardrobe', 'company_id': cls.company.id})
        def product(name, kind, price):
            return cls.env['product.product'].create({'name': name, 'type': 'service', 'invoice_policy': 'order',
                'meb_product_kind': kind, 'list_price': price, 'taxes_id': [Command.clear()],
                'property_account_income_id': cls.company_data['default_account_revenue'].id})
        cls.sheet = product('Test Sheet', 'sheet', 350)
        cls.sheet.write({'meb_sheet_length_mm': 2440, 'meb_sheet_width_mm': 1220, 'meb_portal_published': True})
        cls.edging = product('Test Edging', 'edging', 5)
        cls.edging.uom_id = cls.env.ref('uom.product_uom_foot')
        cls.charge = product('Test Drilling', 'charge', 20)
        cls.partner = cls.env['res.partner'].create({'name': 'Test Customer', 'phone': '+923001234567',
            'category_id': [Command.link(cls.env.ref('meb.partner_tag_customer').id)]})
        cls.company.meb_default_edging_product_id = cls.edging
        cls.user = new_test_user(cls.env, login='meb_operator', groups='base.group_user,meb.group_meb_user', company_id=cls.company.id)

    def booking(self, **extra):
        vals = {'customer_name': 'Test Customer', 'customer_phone': '+923001234567', 'partner_id': self.partner.id, 'bill_to': 'customer', 'legacy_sheet_billing': True,
            'cutting_list_type_id': self.kind.id, 'edging_product_id': self.edging.id,
            'line_ids': [Command.create({'length_mm': to_mm(l), 'width_mm': to_mm(w), 'qty': q,
                'sheet_product_id': self.sheet.id}) for l, w, q in [(79.87,19.87,6),(31.12,19.87,6),(31.12,18.87,3),(23.62,8.87,3)]]}
        vals.update(extra)
        return self.env['meb.customer.booking.form'].create(vals)

    def test_new_booking_defaults_to_carpenter_billing(self):
        carpenter = self.partner.copy({'name': 'Default Billing Carpenter'})
        form = Form(self.env['meb.customer.booking.form'])
        self.assertEqual(form.bill_to, 'carpenter')
        form.partner_id = self.partner
        form.carpenter_id = carpenter
        form.cutting_list_type_id = self.kind
        form.edging_product_id = self.edging
        booking = form.save()
        self.assertEqual(booking.billing_partner_id, carpenter)
        self.assertEqual(self.booking().bill_to, 'customer')
        project = self.env['meb.project'].create({
            'bill_to': 'customer', 'title': 'Customer Billed Project', 'partner_id': self.partner.id, 'carpenter_id': carpenter.id})
        visit = Form(self.env['meb.customer.booking.form'].with_context(**project.action_add_booking()['context']))
        self.assertEqual(visit.bill_to, 'customer')

    def test_sheet_counts_and_confirmation_do_not_render_drawings(self):
        with patch.object(booking_model, 'sheet_diagram', side_effect=AssertionError('Unexpected sheet drawing')), \
                patch.object(booking_model, 'piece_diagram', side_effect=AssertionError('Unexpected piece drawing')):
            booking = self.booking(legacy_sheet_billing=False, size_unit='mm', line_ids=[Command.create({
                'length': 2440, 'width': 1220, 'qty': 2, 'sheet_product_id': self.sheet.id})])
            self.assertEqual(booking.sheet_service_qty, 2)
            self.assertEqual(booking.sheet_summary_ids.layout_qty, 2)
            booking.line_ids.qty = 3
            self.env.flush_all()
            self.assertEqual(booking.sheet_service_qty, 3)
            booking.action_confirm()
            self.assertEqual(booking.inventory_ids.planned_qty, 3)
        self.assertIn('diagram', booking.cutting_plan[0]['sheets'][0])
        self.assertNotIn('diagram', booking.cutting_layout[0]['sheets'][0])
        self.assertNotIn('diagram', booking.cutting_layout[0]['sheets'][0]['pieces'][0])

    def test_project_and_contact_totals_use_stored_balances(self):
        carpenter = self.partner.copy({'name': 'Totals Carpenter'})
        project = self.env['meb.project'].create({'title': 'Stored Totals', 'bill_to': 'customer',
            'partner_id': self.partner.id, 'carpenter_id': carpenter.id})
        booking = self.booking(project_id=project.id, carpenter_id=carpenter.id)
        booking.action_confirm()
        expected = booking.amount_due, booking.amount_received, booking.amount_balance
        self.env.invalidate_all()
        with patch.object(type(booking), '_compute_balance', side_effect=AssertionError('Unexpected accounting scan')):
            self.assertEqual((project.amount_total, project.amount_received, project.amount_balance), expected)
            self.assertEqual((self.partner.meb_billed_total, self.partner.meb_settled_total, self.partner.meb_balance), expected)

    def test_carpenter_login_wizard_creates_a_portal_user_and_clears_password(self):
        carpenter = self.env['res.partner'].create({'name': 'Website Carpenter'})
        self.booking(carpenter_id=carpenter.id, bill_to='carpenter')
        carpenter.write({'category_id': [Command.clear()]})
        self.assertTrue(carpenter.meb_is_carpenter)
        self.assertEqual(carpenter.action_manage_carpenter_login()['res_model'], 'meb.carpenter.login')
        login, password = 'website_carpenter_test', 'CarpenterPass2026!'
        wizard = self.env['meb.carpenter.login'].create({'partner_id': carpenter.id, 'login': login,
            'password': password, 'confirm_password': password})
        wizard.action_save()
        self.assertIn(self.env.ref('meb.partner_tag_carpenter'), carpenter.category_id)
        user = carpenter.user_ids
        self.assertEqual(user.login, login)
        self.assertTrue(user.has_group('base.group_portal'))
        self.assertFalse(wizard.password)
        auth = self.env['res.users'].authenticate({'login': login, 'password': password, 'type': 'password'},
            {'interactive': False})
        self.assertEqual(auth['uid'], user.id)

    def test_fixture_and_unit_switch(self):
        b = self.booking()
        self.assertEqual((b.total_panels, b.total_edging_in, b.total_edging_ft), (18, 2303.64, 191.98))
        entered = b.line_ids[0].length
        b.size_unit = 'mm'
        self.assertEqual(b.line_ids[0].length_mm, entered)
        b.line_ids[0].length_in = 80
        self.assertEqual(b.line_ids[0].length_mm, 2032)
        edging = b.total_edging_ft
        b.edging_allowance_mm = 2
        self.assertGreater(b.total_edging_ft, edging)

    def test_sheet_count_follows_sketches_and_allows_manual_override(self):
        other = self.sheet.copy({'name': 'Second Sheet Type'})
        booking = self.booking(legacy_sheet_billing=False, size_unit='mm', cutting_kerf_mm=0,
            sheet_service_rate=100, line_ids=[
                Command.create({'length': 2440, 'width': 1220, 'qty': 2, 'sheet_product_id': self.sheet.id}),
                Command.create({'length': 2440, 'width': 1220, 'qty': 1, 'sheet_product_id': other.id})])
        self.assertEqual(booking.sheet_service_qty, 3)
        self.assertEqual(booking.sheet_service_qty, sum(plan['sheet_count'] for plan in booking.cutting_plan))
        self.assertEqual(booking.sheet_amount, 300)
        booking.sheet_service_qty = 5
        booking.write({'job_detail': 'Manual count kept', 'sheet_service_rate': 150})
        self.assertEqual(booking.sheet_service_qty, 5)
        self.assertEqual(booking.sheet_amount, 750)
        booking.invalidate_recordset()
        self.assertEqual(booking.sheet_service_qty, 5)
        booking.action_use_sketch_sheet_count()
        self.assertEqual(booking.sheet_service_qty, 3)
        self.assertEqual(booking.sheet_amount, 450)
        booking.line_ids[0].qty = 3
        self.assertEqual(booking.sheet_service_qty, 4)
        booking.sheet_summary_ids.unlink()
        booking.line_ids[0].qty = 4
        self.assertEqual(booking.sheet_service_qty, 5)
        booking.action_confirm()
        booking.action_create_invoice()
        with self.assertRaises(UserError):
            booking.action_use_sketch_sheet_count()

    def test_service_only_sheet_rates_and_free_text_extras(self):
        self.company.income_account_id = False
        common = self.env.ref('meb.product_workshop_service').with_company(self.company)
        common.categ_id.property_account_income_categ_id = False
        booking = self.booking(legacy_sheet_billing=False, sheet_service_qty=3, sheet_service_rate=125.50,
            charge_line_ids=[Command.create({'name': 'Sheet from market', 'qty': 2, 'rate': 400}),
                             Command.create({'name': 'Lamination', 'qty': 3, 'rate': 50})])
        self.assertEqual(booking.sheet_service_qty, 3)
        self.assertEqual(booking.sheet_amount, 376.50)
        self.assertEqual(booking.sheet_summary_ids.mapped('rate'), [0])
        self.assertEqual(booking.charge_line_ids.product_id, common)
        self.assertEqual(booking.charges_amount, 950)
        self.assertEqual(booking.amount_net, booking.edging_amount + 376.50 + 950)
        booking.line_ids[0].qty += 1
        self.assertEqual(booking.sheet_service_rate, 125.50)
        self.assertEqual(booking.charge_line_ids.mapped('rate'), [400, 50])
        booking.write({'sheet_service_qty': 3, 'line_ids': [Command.update(booking.line_ids[0].id, {'qty': 6})]})
        self.assertEqual(booking.sheet_service_qty, 3)
        booking.action_confirm()
        booking.action_create_invoice()
        invoice = booking.invoice_ids
        service_lines = invoice.invoice_line_ids.filtered(lambda line: line.product_id == common)
        self.assertEqual(set(service_lines.mapped('name')), {'Sheet Cutting Service', 'Sheet from market', 'Lamination'})
        self.assertEqual(service_lines.account_id, self.company_data['default_account_revenue'])
        self.assertEqual(invoice.amount_untaxed, booking.amount_net)
        invoice.action_post()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            booking.sheet_service_rate = 1

    def test_workshop_images_include_every_piece_and_validate_fit(self):
        booking = self.booking(legacy_sheet_billing=False, size_unit='mm',
            line_ids=[Command.create({'length': 600, 'width': 300, 'qty': 4, 'panel_name': 'Door',
                'sheet_product_id': self.sheet.id, 'edge_l1': True, 'edge_l2': False, 'edge_w1': False, 'edge_w2': True})])
        plans = booking._workshop_plans()
        pieces = [piece for board in plans[0]['sheets'] for piece in board['pieces']]
        self.assertEqual({piece['number'] for piece in pieces}, {'1.1', '1.2', '1.3', '1.4'})
        self.assertTrue(all(piece['diagram'].startswith('data:image/svg+xml;base64,') for piece in pieces))
        html, _ = self.env['ir.actions.report']._render_qweb_html('meb.report_cutlist', booking.ids)
        doc = html_parser.fromstring(html)
        self.assertFalse(doc.xpath('//table[contains(@class,"workshop_piece_table")]'))
        self.assertEqual(len(doc.xpath('//img[@class="sheet_image"]')), plans[0]['sheet_count'])
        self.assertEqual(len(doc.xpath('//table[contains(@class,"sheet_requirements")]//tbody/tr')), 1)
        self.assertIn(b'Sheets required', html)
        self.assertIn(b'Millimetres (mm)', html)
        self.assertIn(b'Side sections in mm', html)
        for piece in pieces:
            self.assertAlmostEqual(piece['clearances']['left'] + piece['length'] + piece['clearances']['right'], 2440, places=3)
            self.assertAlmostEqual(piece['clearances']['top'] + piece['width'] + piece['clearances']['bottom'], 1220, places=3)
        for section in plans[0]['sheets'][0]['sections']:
            self.assertAlmostEqual(sum(s['length_mm'] for s in section['segments']),
                2440 if section['side'] in ('TOP', 'BOTTOM') else 1220, places=3)
        booking.line_ids.length = 5000
        with self.assertRaises(UserError):
            booking.action_print_cutlist()

    def test_manual_services_validate_rates_and_descriptions(self):
        for vals in ({'sheet_service_rate': -1}, {'sheet_service_qty': -1},
                     {'charge_line_ids': [Command.create({'name': '   ', 'qty': 1, 'rate': 5})]},
                     {'charge_line_ids': [Command.create({'name': 'Labour', 'qty': 0, 'rate': 5})]}):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.booking(legacy_sheet_billing=False, **vals)

    def test_service_migration_keeps_original_charge_and_bill(self):
        self.charge.default_code = 'DRILL'
        booking = self.booking(charge_line_ids=[Command.create({'product_id': self.charge.id, 'qty': 2, 'rate': 15})])
        total, signature = booking.amount_net, booking._commercial_hash()
        self.env.flush_all()
        self.env.cr.execute("UPDATE meb_booking_charge_line SET name='' WHERE id=%s", [booking.charge_line_ids.id])
        migrate = runpy.run_path(str(Path(__file__).parents[1] / 'migrations/20.0.1.9.0/pre-migrate.py'))['migrate']
        migrate(self.env.cr, '20.0.1.8.0')
        self.env.invalidate_all()
        self.assertTrue(booking.legacy_sheet_billing)
        self.assertEqual(booking.charge_line_ids.name, self.charge.display_name)
        self.assertEqual((booking.charge_line_ids.qty, booking.charge_line_ids.rate), (2, 15))
        self.assertEqual((booking.amount_net, booking._commercial_hash()), (total, signature))

    def test_entered_sizes_survive_unit_changes_and_reload(self):
        booking = self.booking(line_ids=[Command.create({
            'length': 20, 'width': 10, 'sheet_product_id': self.sheet.id})])
        for unit, mm in [('mm', 20), ('cm', 200), ('inch', 508), ('inch', 508)]:
            with Form(booking) as form:
                form.size_unit = unit
                with form.line_ids.edit(0) as line:
                    self.assertEqual((line.length, line.width), (20, 10))
                    self.assertEqual(line.length_mm, mm)
            booking.invalidate_recordset()
            booking.line_ids.invalidate_recordset()
            self.assertEqual((booking.line_ids.length, booking.line_ids.width), (20, 10))
            self.assertEqual(booking.line_ids.length_mm, mm)
        booking.size_unit = 'mm'
        self.assertEqual(booking.line_ids.length_mm, 20)
        booking.write({'size_unit': 'cm', 'line_ids': [Command.update(booking.line_ids.id, {'length': 30})]})
        self.assertEqual(booking.line_ids.length_mm, 300)
        booking.line_ids.write({'length_mm': 250})
        self.assertEqual(booking.line_ids.length, 25)
        booking.size_unit = 'inch'
        self.assertEqual(booking.line_ids.length_mm, 635)

    def test_carpenter_input_units_and_live_millimetres(self):
        form = Form(self.env['meb.customer.booking.form'])
        form.bill_to = 'customer'
        form.partner_id = self.partner
        form.cutting_list_type_id = self.kind
        form.edging_product_id = self.edging
        with form.line_ids.new() as line:
            line.sheet_product_id = self.sheet
            line.length_in = 20
            line.width_in = 10
            self.assertEqual((line.length_mm, line.width_mm), (508, 254))
        for unit, field, mm in [('cm', 'cm', 200), ('mm', 'mm', 20), ('inch', 'in', 508)]:
            form.size_unit = unit
            with form.line_ids.edit(0) as line:
                self.assertEqual(getattr(line, 'length_' + field), 20)
                self.assertEqual(line.length_mm, mm)
        form.size_unit = 'mm'
        with form.line_ids.edit(0) as line:
            line.length_mm = 30
            line.width_mm = 15
            self.assertEqual((line.length, line.width), (30, 15))
        form.size_unit = 'cm'
        with form.line_ids.edit(0) as line:
            self.assertEqual((line.length_cm, line.width_cm), (30, 15))
            self.assertEqual((line.length_mm, line.width_mm), (300, 150))
        booking = form.save()
        booking.line_ids.invalidate_recordset()
        self.assertEqual((booking.line_ids.length, booking.line_ids.length_mm), (30, 300))

    def test_fractional_carpenter_values_survive_form_save(self):
        booking = self.booking(line_ids=[Command.create({
            'length_in': 79.87, 'width_in': 19.87, 'sheet_product_id': self.sheet.id})])
        for unit in ('cm', 'mm', 'inch'):
            with Form(booking) as form:
                form.size_unit = unit
            booking.line_ids.invalidate_recordset()
            self.assertEqual((booking.line_ids.length, booking.line_ids.width), (79.87, 19.87), unit)
            self.assertEqual(booking.line_ids.length_mm, to_mm(79.87, unit))

    def test_unit_change_checks_panel_limit_and_lock(self):
        booking = self.booking(size_unit='mm', line_ids=[Command.create({
            'length': 500, 'width': 100, 'sheet_product_id': self.sheet.id})])
        self.company.meb_max_panel_mm = 1000
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            booking.size_unit = 'inch'
        booking.action_confirm()
        booking.action_create_invoice()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            booking.size_unit = 'cm'

    def test_one_booking_contains_numbered_jobs_and_combined_balance(self):
        carpenter = self.partner.copy({'name': 'One Booking Carpenter'})
        first = self.booking(carpenter_id=carpenter.id, bill_to='carpenter', legacy_sheet_billing=False,
            sheet_service_rate=100, line_ids=[Command.create({'length': 20, 'width': 10, 'qty': 1, 'sheet_product_id': self.sheet.id})])
        first.action_confirm()
        original = first._commercial_hash(), first.amount_net, first.line_ids.length_mm
        action = first.action_add_job()
        self.assertEqual(action['target'], 'new')
        self.assertTrue(action['context']['meb_job_form'])
        second = self.env[first._name].with_context(**action['context']).create({'size_unit': 'cm',
            'sheet_service_rate': 50, 'line_ids': [Command.create({'length': 20, 'width': 10, 'qty': 2, 'sheet_product_id': self.sheet.id})]})
        self.assertEqual(second.job_number, 2)
        self.assertEqual(first.job_number, 1)
        self.assertEqual(second.order_name, first.name)
        self.assertEqual(second.display_name, first.name + ' / Job 2')
        self.assertEqual(second.action_confirm()['type'], 'ir.actions.act_window_close')
        self.assertEqual(first.order_job_ids, first | second)
        self.assertFalse(first.is_job)
        self.assertTrue(second.is_job)
        self.assertEqual(first.project_id.main_booking_id, first)
        domain = ast.literal_eval(self.env.ref('meb.action_bookings').domain)
        self.assertEqual(self.env[first._name].search(domain + [('id', 'in', (first | second).ids)]), first)
        self.assertEqual((first._commercial_hash(), first.amount_net, first.line_ids.length_mm), original)
        self.assertEqual((first.line_ids.length, second.line_ids.length), (20, 20))
        self.assertEqual((first.line_ids.length_mm, second.line_ids.length_mm), (508, 200))
        self.assertEqual(first.order_total, first.amount_due + second.amount_due)
        self.assertEqual(first.order_panels, 3)
        self.assertEqual(first._print_jobs(), first | second)
        self.assertEqual(first.with_context(meb_job_form=True)._print_jobs(), first)
        self.assertIn('Job 1', first._csv_data())
        self.assertIn('Job 2', first._csv_data())
        self.assertEqual(second.action_open_order()['res_id'], first.id)
        self.assertFalse(second.action_open_order()['context']['meb_job_form'])
        cash = self.company_data['default_journal_cash']
        method = cash.inbound_payment_method_line_ids[:1]
        method.payment_account_id = cash.default_account_id
        receipt = first.action_register_advance()
        self.assertEqual(receipt['context']['default_project_id'], first.project_id.id)
        wizard = self.env['meb.advance'].with_context(**receipt['context']).create({
            'amount': first.order_balance, 'journal_id': cash.id, 'payment_method_line_id': method.id})
        self.assertEqual(wizard.action_register()['res_id'], first.id)
        self.assertEqual(first.order_balance, 0)
        self.assertEqual(first.order_received, first.order_total)
        self.assertEqual(first.order_payment_count, 2)
        first.action_complete_order()
        first.action_close_order()
        self.assertEqual(first.order_state, 'closed')
        with self.assertRaises(UserError):
            first.action_add_job()
        first.action_reopen_order()
        self.assertFalse(first.project_closed)
        with self.assertRaises(UserError):
            first.unlink()

    def test_inline_job_has_its_own_size_unit_and_edging_product(self):
        carpenter = self.partner.copy({'name': 'Inline Job Carpenter'})
        first = self.booking(carpenter_id=carpenter.id, bill_to='carpenter')
        with self.assertRaises(AccessError):
            first.with_user(self.user).action_add_job_inline()
        second = self.env['meb.customer.booking.form'].browse(first.action_add_job_inline())
        other_edging = self.edging.copy({'name': 'Job Specific Edging'})
        second.write({'size_unit': 'mm', 'edging_product_id': other_edging.id})
        self.assertEqual((first.size_unit, second.size_unit), ('inch', 'mm'))
        self.assertEqual((first.edging_product_id, second.edging_product_id), (self.edging, other_edging))
        self.assertEqual(first.project_id, second.project_id)
        self.assertEqual(second.action_print_job_receipt()['report_name'], 'meb.booking_document')
        second.line_ids = [Command.create({'length_mm': 200, 'width_mm': 100, 'sheet_product_id': self.sheet.id})]
        self.assertIs(second.with_context(meb_job_form=True, meb_inline_job=True).action_confirm(), True)
        self.assertEqual(second.state, 'confirmed')

    def test_receipts_select_one_job_or_all_jobs_without_changing_balances(self):
        carpenter = self.partner.copy({'name': 'Receipt Carpenter'})
        first = self.booking(carpenter_id=carpenter.id, bill_to='carpenter', job_detail='First visit cutting', discount_amount=25)
        first.action_confirm()
        context = first.action_add_job()['context']
        second = self.env[first._name].with_context(**context).create({
            'size_unit': 'cm', 'job_detail': 'Second visit front panels', 'sheet_service_rate': 100,
            'line_ids': [Command.create({'length': 20, 'width': 10, 'sheet_product_id': self.sheet.id})]})
        second.action_confirm()
        third = self.env[first._name].with_context(**context).create({
            'size_unit': 'mm', 'job_detail': 'Third visit edging',
            'line_ids': [Command.create({'length': 500, 'width': 200, 'sheet_product_id': self.sheet.id})]})
        third.action_confirm()
        draft = self.env[first._name].with_context(**context).create({'job_detail': 'Draft visit quote',
            'size_unit': 'mm', 'sheet_service_rate': 1000,
            'line_ids': [Command.create({'length': 400, 'width': 100, 'sheet_product_id': self.sheet.id})]})
        cancelled = self.env[first._name].with_context(**context).create({'job_detail': 'Cancelled visit'})
        cancelled._set_state('cancel')
        report = self.env['ir.actions.report']
        jobs = first | second | third
        before = [(job._commercial_hash(), job.amount_due, job.amount_received, job.amount_balance) for job in jobs]
        self.assertEqual(first.action_print_booking()['report_name'], 'meb.booking_all_document')
        self.assertEqual(second.action_print_booking()['report_name'], 'meb.booking_all_document')
        self.assertEqual(second.action_print_booking()['context']['active_ids'], first.ids)
        for job in jobs:
            self.assertEqual(job.action_print_job_receipt()['report_name'], 'meb.booking_document')
            html, _ = report._render_qweb_html('meb.report_job_receipt', job.ids)
            self.assertIn(job.job_detail.encode(), html)
            self.assertNotIn(b'ALL JOBS TOTAL', html)
            for other in jobs - job:
                self.assertNotIn(other.job_detail.encode(), html)
        for selected in (first, second, jobs):
            html, _ = report.with_context(meb_job_form=True)._render_qweb_html('meb.report_booking', selected.ids)
            doc = html_parser.fromstring(html)
            self.assertEqual(len(doc.xpath('//table[@class="company_box"]')), 1)
            self.assertEqual(len(doc.xpath('//div[@class="page meb_print"]')), 1)
            self.assertEqual(len(doc.xpath('//section[@class="order_receipt_job"]')), 4)
            self.assertEqual(len(doc.xpath('//table[contains(@class,"job_charges")]')), 4)
            self.assertIn('-25.00', doc.xpath('//table[contains(@class,"job_charges")]')[0].text_content().replace('\ufeff', ''))
            self.assertFalse(doc.xpath('//table[@class="bill_charges"]'))
            self.assertEqual(html.count(b'Net Balance:'), 1)
            self.assertEqual(len(doc.xpath('//table[contains(@class,"order_receipt_summary")]')), 1)
            self.assertEqual(len(doc.xpath('//table[@class="panel_table"]')), 4)
            for job in jobs:
                self.assertIn(job.job_detail.encode(), html)
            self.assertNotIn(b'Cancelled visit', html)
            self.assertIn(draft.job_detail.encode(), html)
            self.assertIn(b'DRAFT QUOTE', html)
            summary = doc.xpath('//table[contains(@class,"order_receipt_summary")]//tr[@class="grand_total"]')[0]
            self.assertIn(f'{sum(jobs.mapped("amount_balance")):,.2f}', summary.text_content())
        self.assertEqual([(job._commercial_hash(), job.amount_due, job.amount_received, job.amount_balance) for job in jobs], before)

    def test_project_visits_installments_and_closure(self):
        carpenter = self.partner.copy({'name': 'Project Carpenter', 'phone': 'project carpenter'})
        project = self.env['meb.project'].create({'title': 'Ahmed Almari', 'partner_id': self.partner.id,
            'carpenter_id': carpenter.id, 'bill_to': 'carpenter'})
        self.assertEqual(project.state, 'open')
        context = project.action_add_booking()['context']
        self.assertEqual(context['default_partner_id'], self.partner.id)
        self.assertEqual(context['default_carpenter_id'], carpenter.id)
        self.assertEqual(context['default_bill_to'], 'carpenter')
        first = self.booking(project_id=project.id, carpenter_id=carpenter.id, bill_to='carpenter', order_date='2026-01-01')
        second = self.booking(project_id=project.id, carpenter_id=carpenter.id, bill_to='carpenter', order_date='2026-01-02')
        draft = self.booking(project_id=project.id, carpenter_id=carpenter.id, bill_to='carpenter')
        self.assertEqual(project.amount_total, 0)
        for booking in first | second:
            booking.action_confirm()
        self.assertEqual(project.state, 'progress')
        self.assertEqual(project.amount_total, first.amount_due + second.amount_due)
        cash = self.company_data['default_journal_cash']
        method = cash.inbound_payment_method_line_ids[:1]
        method.payment_account_id = cash.default_account_id
        receipt = {'journal_id': cash.id, 'payment_method_line_id': method.id,
                   'paid_by_id': self.partner.id, 'date': '2026-01-03'}
        self.env['meb.advance'].create(dict(receipt, booking_id=first.id, amount=100)).action_register()
        first_remaining = first.amount_balance
        payment = self.env['meb.advance'].create(dict(receipt, project_id=project.id, amount=first_remaining + 50))
        payment.action_register()
        self.assertEqual(first.amount_balance, 0)
        self.assertEqual(second.amount_received, 50)
        self.assertEqual(project.amount_received, first.amount_due + 50)
        self.assertEqual(len(project.payment_ids), 3)
        self.assertEqual(sum(project.payment_ids.mapped('amount')), project.amount_received)
        self.assertEqual(project.payment_ids.meb_paid_by_id, self.partner)
        self.assertEqual(project.payment_ids.partner_id, carpenter)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.env['meb.advance'].create(dict(receipt, project_id=project.id, amount=project.amount_balance + 1)).action_register()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            project.action_complete_work()
        draft.unlink()
        project.action_complete_work()
        self.assertTrue(all((first | second).mapped('work_done')))
        self.assertEqual(project.state, 'work_done')
        with self.assertRaises(UserError), self.env.cr.savepoint():
            project.action_close()
        self.env['meb.advance'].create(dict(receipt, project_id=project.id, amount=project.amount_balance)).action_register()
        project.action_close()
        self.assertEqual(project.state, 'closed')
        self.assertEqual(project.with_user(self.user).amount_balance, 0)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.booking(project_id=project.id, carpenter_id=carpenter.id, bill_to='carpenter')
        with self.assertRaises(UserError), self.env.cr.savepoint():
            first.line_ids[0].qty = 99
        first.action_create_invoice()
        first.invoice_ids.action_post()
        self.assertEqual(first.invoice_ids.amount_residual, 0)
        self.assertEqual(project.state, 'closed')
        project.action_reopen()
        self.assertFalse(project.is_closed)
        self.assertEqual(self.partner.meb_customer_project_ids, project)
        self.assertEqual(carpenter.meb_carpenter_project_ids, project)

    def test_continue_earlier_booking_preserves_commercial_history(self):
        carpenter = self.partner.copy({'name': 'Earlier Booking Carpenter'})
        separate = self.booking(carpenter_id=carpenter.id)
        journal = self.company_data['default_journal_bank']
        method = journal.inbound_payment_method_line_ids[:1]
        method.payment_account_id = self.company_data['default_account_assets']
        for invoiced in (False, True):
            booking = self.booking(carpenter_id=carpenter.id, bill_to='carpenter')
            booking.action_confirm()
            self.env['meb.advance'].create({'booking_id': booking.id, 'amount': 100,
                'journal_id': journal.id, 'payment_method_line_id': method.id}).action_register()
            if invoiced:
                booking.action_create_invoice()
                booking.invoice_ids.action_post()
            before = (booking.state, booking._commercial_hash(), booking.amount_due, booking.amount_received,
                      booking.amount_balance, booking.sale_order_id, booking.invoice_ids, booking.payment_ids)
            action = booking.action_continue_as_project()
            project = booking.project_id
            self.assertEqual(action['res_id'], project.id)
            self.assertEqual(action['views'], [(False, 'form')])
            self.assertEqual(project.booking_ids, booking)
            self.assertEqual(project.billing_partner_id, carpenter)
            self.assertEqual(project.start_date, booking.order_date)
            self.assertEqual(project.title, booking.name)
            self.assertEqual((project.amount_total, project.amount_received, project.amount_balance), before[2:5])
            self.assertEqual((booking.state, booking._commercial_hash(), booking.amount_due, booking.amount_received,
                              booking.amount_balance, booking.sale_order_id, booking.invoice_ids, booking.payment_ids), before)
            self.assertEqual(booking.action_continue_as_project()['res_id'], project.id)
            self.assertFalse(separate.project_id)
            if invoiced:
                with self.assertRaises(UserError):
                    booking.line_ids[0].qty += 1

    def test_continue_earlier_booking_validation_and_access(self):
        booking = self.booking()
        with self.assertRaises(UserError):
            booking.action_continue_as_project()
        self.assertFalse(booking.project_id)
        booking.carpenter_id = self.partner.copy({'name': 'Cancelled Job Carpenter'})
        booking._cancel('Cancelled test booking')
        with self.assertRaises(UserError):
            booking.action_continue_as_project()
        with self.assertRaises(AccessError):
            booking.with_user(self.env.ref('base.public_user')).action_continue_as_project()

    def test_project_defaults_and_identity_guards(self):
        carpenter = self.partner.copy({'name': 'Visit Carpenter', 'phone': 'visit carpenter'})
        project = self.env['meb.project'].create({'bill_to': 'customer', 'title': 'Kitchen', 'partner_id': self.partner.id,
            'carpenter_id': carpenter.id})
        form = Form(self.env['meb.customer.booking.form'].with_context(**project.action_add_booking()['context']))
        self.assertEqual(form.partner_id, self.partner)
        self.assertEqual(form.carpenter_id, carpenter)
        self.assertEqual(form.project_id, project)
        form.edging_product_id = self.edging
        with form.line_ids.new() as line:
            line.length_in = 40
            line.width_in = 20
            line.sheet_product_id = self.sheet
        booking = form.save()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            project.bill_to = 'carpenter'
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            booking.bill_to = 'carpenter'
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            project.is_closed = True
        with self.assertRaises(UserError), self.env.cr.savepoint():
            project.unlink()
        other_company = self.env['res.company'].create({'name': 'Other Project Company'})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            project.with_user(self.user).with_context(allowed_company_ids=[other_company.id]).read(['title'])
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            project.with_user(self.env.ref('base.public_user')).read(['title'])
        booking.action_confirm()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            booking.project_id = False

    def test_project_jobs_keep_separate_units_and_totals(self):
        carpenter = self.partner.copy({'name': 'Project Account Carpenter'})
        project = self.env['meb.project'].create({
            'title': 'Two Stage Kitchen', 'partner_id': self.partner.id, 'carpenter_id': carpenter.id})
        self.assertEqual(project.bill_to, 'carpenter')
        jobs = self.env['meb.customer.booking.form']
        for unit in ('inch', 'cm'):
            jobs |= jobs.create({'project_id': project.id, 'size_unit': unit,
                'cutting_list_type_id': self.kind.id, 'edging_product_id': self.edging.id,
                'line_ids': [Command.create({'length': 20, 'width': 10, 'sheet_product_id': self.sheet.id})]})
        self.assertEqual(jobs.mapped('size_unit'), ['inch', 'cm'])
        self.assertEqual(jobs.mapped('billing_partner_id'), carpenter)
        self.assertEqual(jobs.line_ids.mapped('length_mm'), [508, 200])
        for job in jobs:
            job.action_confirm()
        self.assertEqual(project.amount_total, sum(jobs.mapped('amount_due')))
        self.assertEqual(project.amount_balance, sum(jobs.mapped('amount_balance')))
        self.assertEqual(jobs[0].action_view_project()['res_id'], project.id)
        project.action_complete_work()
        self.assertEqual(project.state, 'work_done')
        with self.assertRaises(UserError), self.env.cr.savepoint():
            project.action_close()

    def test_project_payment_split_is_atomic(self):
        carpenter = self.partner.copy({'name': 'Atomic Carpenter', 'phone': 'atomic carpenter'})
        project = self.env['meb.project'].create({'bill_to': 'customer', 'title': 'Atomic Project', 'partner_id': self.partner.id,
            'carpenter_id': carpenter.id})
        first = self.booking(project_id=project.id, carpenter_id=carpenter.id, order_date='2026-01-01')
        second = self.booking(project_id=project.id, carpenter_id=carpenter.id, order_date='2026-01-02')
        for booking in first | second:
            booking.action_confirm()
        cash = self.company_data['default_journal_cash']
        method = cash.inbound_payment_method_line_ids[:1]
        method.payment_account_id = cash.default_account_id
        payment = self.env['meb.advance'].create({'project_id': project.id, 'amount': project.amount_balance,
            'journal_id': cash.id, 'payment_method_line_id': method.id})
        original = type(payment).action_register
        def fail_second(wizard):
            if wizard.booking_id == second:
                raise UserError('Second receipt failed')
            return original(wizard)
        with self.assertRaisesRegex(UserError, 'Second receipt failed'), self.env.cr.savepoint():
            with patch.object(type(payment), 'action_register', fail_second):
                payment.action_register()
        self.assertFalse(project.payment_ids)
        self.assertFalse(project.booking_ids.invoice_ids)
        self.assertEqual(project.amount_received, 0)

    def test_cutting_rows_default_to_previous_sheet(self):
        lcb = self.sheet.copy({'name': 'LCB', 'company_id': self.company.id})
        other = self.sheet.copy({'name': 'UV Sheet', 'company_id': self.company.id})
        form = Form(self.env['meb.customer.booking.form'])
        form.bill_to = 'customer'
        form.partner_id = self.partner
        form.cutting_list_type_id = self.kind
        form.edging_product_id = self.edging
        for expected, selected in ((lcb, lcb), (lcb, other), (other, other)):
            with form.line_ids.new() as line:
                self.assertEqual(line.sheet_product_id, expected)
                line.sheet_product_id = selected
                line.length_in = 40
                line.width_in = 20
        booking = form.save()
        self.assertEqual(booking.line_ids.mapped('sheet_product_id'), lcb | other)
        with Form(booking) as edit:
            with edit.line_ids.new() as line:
                self.assertEqual(line.sheet_product_id, other)
                line.length_in = 30
                line.width_in = 10
        self.assertEqual(booking.line_ids[-1].sheet_product_id, other)
        self.assertEqual(Form(self.env['meb.customer.booking.form']).next_sheet_product_id, lcb)
        other_company = self.env['res.company'].create({'name': 'Other Sheet Company'})
        foreign = lcb.copy({'name': 'LCB foreign', 'company_id': other_company.id})
        lcb.active = False
        blank = self.env['meb.customer.booking.form'].new({'company_id': self.company.id})
        self.assertTrue(blank.next_sheet_product_id)
        self.assertNotIn(blank.next_sheet_product_id, lcb | foreign)

    def test_new_form_live_prices_dimensions_and_save(self):
        self.sheet.write({'meb_sheet_length_in': 80, 'meb_sheet_width_in': 40})
        form = Form(self.env['meb.customer.booking.form'])
        form.bill_to = 'customer'
        form.partner_id = self.partner
        form.cutting_list_type_id = self.kind
        form.edging_product_id = self.edging
        form.size_unit = 'cm'
        form.sheet_waste_pct = 0
        form.cutting_kerf_mm = 0
        with form.line_ids.new() as line:
            line.sheet_product_id = self.sheet
            line.length_cm = 101.6
            line.width_cm = 50.8
            line.qty = 4
            self.assertEqual(line.length_cm, 101.6)
            self.assertEqual(line.width_mm, 508)
            line.width_cm = 25.4
            self.assertEqual(line.width_in, 10)
            line.width_cm = 50.8
            self.assertEqual(line.width_cm, 50.8)
            self.assertEqual(line.width_in, 20)
        self.assertEqual(len(form.sheet_summary_ids), 1)
        self.assertEqual(form.sheet_service_rate, 0)
        form.sheet_service_rate = 350
        self.assertEqual(form.sheet_service_qty, 1)
        self.assertEqual(form.sheet_amount, 350)
        self.assertEqual(form.cutting_plan[0]['sheet_count'], 1)
        self.assertEqual(form.edging_rate, 5)
        self.assertEqual(form.amount_net, 350 + form.edging_amount)
        booking = form.save()
        self.assertEqual(booking.size_unit, 'cm')
        self.assertEqual(booking.line_ids.length_mm, 1016)
        self.assertEqual(booking.line_ids.width_mm, 508)
        self.assertEqual(len(booking.sheet_summary_ids), 1)
        with Form(booking) as edit:
            with edit.line_ids.edit(0) as line:
                line.qty = 8
            self.assertEqual(edit.sheet_service_qty, 2)
            self.assertEqual(edit.sheet_amount, 700)
            self.assertEqual(edit.cutting_plan[0]['sheet_count'], 2)
        self.assertFalse(booking.sheet_summary_ids.qty_overridden)
        with Form(booking) as edit:
            edit.size_unit = 'mm'
            with edit.line_ids.edit(0) as line:
                line.width_mm = 254
                self.assertEqual(line.width_cm, 25.4)
        with Form(booking) as edit:
            edit.line_ids.remove(0)
            self.assertEqual(len(edit.sheet_summary_ids), 0)
            self.assertEqual(edit.sheet_amount, 0)

    def test_sheet_units_and_live_rounding_precision(self):
        template = self.sheet.product_tmpl_id
        form = Form(template)
        form.meb_sheet_length_in = 80
        form.meb_sheet_width_in = 40
        self.assertEqual(form.meb_sheet_length_cm, 203.2)
        self.assertEqual(form.meb_sheet_width_mm, 1016)
        form.meb_sheet_width_cm = 50.8
        self.assertEqual(form.meb_sheet_width_in, 20)
        form.save()
        line = self.booking().line_ids[0]
        form = Form(line, view=self.env['ir.ui.view'].create({
            'name': 'test.meb.units', 'model': line._name,
            'arch': '<form><field name="length_in"/><field name="length_cm"/><field name="length_mm"/><field name="width_in"/><field name="width_cm"/><field name="width_mm"/></form>'}))
        form.length_in = 79.87
        self.assertEqual(form.length_mm, 2028.698)
        self.assertEqual(form.length_cm, 202.87)
        variant = Form(self.sheet)
        variant.meb_sheet_width_in = 40
        self.assertEqual(variant.meb_sheet_width_cm, 101.6)
        variant.meb_sheet_length_cm = 127
        self.assertEqual(variant.meb_sheet_length_in, 50)

    def test_quantity_pricelist_and_charge_rates(self):
        pricelist = self.env['product.pricelist'].create({'name': 'MEB tiers', 'currency_id': self.env.company.currency_id.id,
            'item_ids': [Command.create({'applied_on': '0_product_variant', 'product_id': self.sheet.id,
                                        'min_quantity': 2, 'compute_price': 'fixed', 'fixed_price': 300})]})
        b = self.booking(pricelist_id=pricelist.id, charge_line_ids=[Command.create({'product_id': self.charge.id})])
        row = b.sheet_summary_ids
        self.assertEqual(row.rate, 300)
        row.qty = 1
        self.assertEqual(row.rate, 350)
        self.assertEqual(b.charge_line_ids.rate, 20)
        row.rate = 123
        self.assertEqual(b.sheet_amount, 123)
        row.customer_supplied = True
        self.assertEqual(b.sheet_amount, 0)

    def test_layout_quantity_exceeds_area_estimate(self):
        self.sheet.write({'meb_sheet_length_in': 80, 'meb_sheet_width_in': 40})
        b = self.booking(sheet_waste_pct=0, cutting_kerf_mm=0, line_ids=[Command.create({
            'length_in': 50, 'width_in': 25, 'qty': 2, 'sheet_product_id': self.sheet.id})])
        self.assertEqual(b.sheet_summary_ids.layout_qty, 2)
        self.assertEqual(b.sheet_summary_ids.suggested_qty, 2)
        self.assertEqual(b.sheet_amount, 700)

    def test_sheet_sync_override_and_customer_material(self):
        b = self.booking()
        row = b.sheet_summary_ids
        self.assertEqual(len(row), 1)
        row.qty = 9
        self.assertTrue(row.qty_overridden)
        b.line_ids[0].qty = 7
        self.assertEqual(row.qty, 9)
        row.customer_supplied = True
        self.assertEqual(b.sheet_amount, 0)
        other = self.sheet.copy({'name': 'Other Sheet'})
        b.line_ids[0].sheet_product_id = other
        self.assertEqual(len(b.sheet_summary_ids), 2)
        b.line_ids[0].unlink()
        self.assertEqual(len(b.sheet_summary_ids), 1)
        self.assertEqual(b.sheet_summary_ids.qty, 9)

    def test_customer_sheet_inventory_is_received_and_cleared_with_work(self):
        booking = self.booking(legacy_sheet_billing=False)
        self.assertEqual(booking.dashboard_balance, 0)
        self.assertFalse(booking.inventory_ids)
        booking.action_confirm()
        row = booking.inventory_ids.ensure_one()
        self.assertGreater(row.planned_qty, 0)
        self.assertEqual(row.received_qty, row.planned_qty)
        self.assertEqual(row.on_hand_qty, row.planned_qty)
        self.assertEqual(booking.dashboard_inventory_qty, row.planned_qty)
        action = self.env.ref('meb.action_booking_inventory')
        self.assertIn(row, self.env[row._name].search(ast.literal_eval(action.domain)))
        with self.assertRaises(UserError):
            booking.action_confirm()
        self.assertEqual(booking.inventory_ids, row)
        self.assertEqual(booking.dashboard_balance, booking.amount_balance)
        row.received_qty = 3
        self.assertEqual(row.on_hand_qty, 3)
        self.assertEqual(booking.dashboard_inventory_qty, 3)
        self.assertIn('Test Sheet: 3', booking.dashboard_inventory_summary)
        booking.action_complete_work()
        self.assertEqual(row.consumed_qty, 3)
        self.assertEqual(row.on_hand_qty, 0)
        self.assertEqual(booking.dashboard_inventory_qty, 0)
        with self.assertRaises(UserError):
            row.received_qty = 4

    def test_inventory_upgrade_receives_only_empty_active_rows(self):
        active, adjusted, completed, cancelled = [self.booking() for _ in range(4)]
        for booking in (active, adjusted, completed, cancelled):
            booking.action_confirm()
            booking.inventory_ids.received_qty = 0
        adjusted.inventory_ids.received_qty = 1
        completed.action_complete_work()
        cancelled._cancel('Cancelled before receiving sheets')
        migration = Path(__file__).parents[1] / 'migrations/20.0.1.10.32/post-migrate.py'
        migrate = runpy.run_path(str(migration))['migrate']
        migrate(self.env.cr, '20.0.1.10.31')
        self.env.invalidate_all()
        self.assertEqual(active.inventory_ids.on_hand_qty, active.inventory_ids.planned_qty)
        self.assertEqual(adjusted.inventory_ids.on_hand_qty, 1)
        self.assertEqual(completed.inventory_ids.on_hand_qty, 0)
        self.assertEqual(cancelled.inventory_ids.on_hand_qty, 0)
        active.inventory_ids.received_qty = 1
        migrate(self.env.cr, '20.0.1.10.31')
        self.assertEqual(active.inventory_ids.on_hand_qty, 1)

    def test_operator_can_only_create_own_draft_bookings(self):
        operator = new_test_user(self.env, login='meb_booking_operator', groups='meb.group_meb_operator',
            company_id=self.company.id)
        other_booking = self.booking()
        own_booking = self.env['meb.customer.booking.form'].with_user(operator).create({
            'customer_name': self.partner.name, 'customer_phone': self.partner.phone,
            'partner_id': self.partner.id, 'bill_to': 'customer',
            'cutting_list_type_id': self.kind.id, 'edging_product_id': self.edging.id,
            'line_ids': [Command.create({'length_mm': 400, 'width_mm': 300, 'sheet_product_id': self.sheet.id})],
        })
        self.assertEqual(own_booking.with_user(operator).read(['name'])[0]['name'], own_booking.name)
        self.assertTrue(own_booking.sudo().access_token)
        with self.assertRaises(AccessError):
            own_booking.read(['access_token'])
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            own_booking.copy({'access_token': 'untrusted-token'})
        self.assertNotIn(other_booking.id, self.env['meb.customer.booking.form'].with_user(operator).search([]).ids)
        self.assertFalse(self.env['meb.project'].with_user(operator).has_access('read'))
        with self.assertRaises(AccessError):
            own_booking.with_user(operator).action_confirm()

    def test_sale_invoice_and_staleness(self):
        b = self.booking(discount_amount=10, charge_line_ids=[Command.create({'product_id': self.charge.id, 'qty': 2})])
        b.action_confirm()
        b.action_create_sale_order()
        order = b.sale_order_id
        b.action_create_sale_order()
        self.assertEqual(b.sale_order_id, order)
        self.assertEqual(set(order.order_line.mapped('meb_source')), {'edging','sheet','charge','discount'})
        unrelated = self.env['sale.order.line'].create({'order_id': order.id, 'product_id': self.charge.id, 'product_uom_qty': 1, 'price_unit': 12})
        b.line_ids[0].qty = 8
        self.assertTrue(b.sale_order_outdated)
        with self.assertRaises(UserError): b.action_create_invoice()
        b.action_update_sale_order()
        self.assertTrue(unrelated.exists())
        self.assertFalse(b.sale_order_outdated)
        b.action_create_invoice()
        invoice = b.invoice_ids
        self.assertEqual(len(invoice), 1)
        self.assertAlmostEqual(invoice.amount_untaxed, b.amount_net + 12, places=2)
        b.action_create_invoice()
        self.assertEqual(b.invoice_ids, invoice)
        with self.assertRaises(UserError): b.line_ids[0].qty = 1
        with self.assertRaises(UserError): b.sheet_summary_ids.rate = 1
        with self.assertRaises(UserError): b.line_ids[0].unlink()
        with self.assertRaises(AccessError): b.write({'state': 'done'})
        with self.assertRaises(UserError): b.action_done()

    def test_posted_advance_and_done(self):
        b = self.booking()
        b.action_confirm()
        journal = self.company_data['default_journal_bank']
        method = journal.inbound_payment_method_line_ids[:1]
        method.payment_account_id = self.company_data['default_account_assets']
        wizard = self.env['meb.advance'].create({'booking_id': b.id, 'amount': b.amount_net,
            'journal_id': journal.id, 'payment_method_line_id': method.id})
        wizard.action_register()
        self.assertEqual(b.payment_ids.move_id.state, 'posted')
        self.assertEqual(b.advance_amount, b.amount_net)
        self.assertEqual(b.amount_balance, 0)
        b.action_create_invoice()
        b.invoice_ids.action_post()
        self.assertEqual(b.invoice_ids.amount_residual, 0)
        b.action_done()
        self.assertEqual(b.state, 'done')

    def test_receipts_create_one_draft_invoice_and_reconcile_on_posting(self):
        booking = self.booking()
        booking.action_confirm()
        journal = self.company_data['default_journal_bank']
        method = journal.inbound_payment_method_line_ids[:1]
        method.payment_account_id = self.company_data['default_account_assets']
        self.assertFalse(booking.invoice_ids)
        invoice = self.env['account.move']
        for amount in (100, 50):
            self.env['meb.advance'].create({'booking_id': booking.id, 'amount': amount,
                'journal_id': journal.id, 'payment_method_line_id': method.id}).action_register()
            self.assertEqual(len(booking.invoice_ids), 1)
            self.assertEqual(booking.invoice_ids.state, 'draft')
            self.assertFalse(booking.invoice_posted)
            if invoice:
                self.assertEqual(booking.invoice_ids, invoice)
            invoice = booking.invoice_ids
        self.assertEqual(booking.state, 'invoiced')
        self.assertEqual(booking.advance_amount, 150)
        invoice.action_post()
        self.assertTrue(booking.invoice_posted)
        self.assertAlmostEqual(invoice.amount_residual, invoice.amount_total - 150)

    def test_invoice_failure_rolls_back_the_receipt(self):
        booking = self.booking()
        booking.action_confirm()
        journal = self.company_data['default_journal_bank']
        method = journal.inbound_payment_method_line_ids[:1]
        method.payment_account_id = self.company_data['default_account_assets']
        wizard = self.env['meb.advance'].create({'booking_id': booking.id, 'amount': 100,
            'journal_id': journal.id, 'payment_method_line_id': method.id})
        with self.assertRaisesRegex(UserError, 'Invoice setup failed'), self.env.cr.savepoint():
            with patch.object(type(booking), 'action_create_invoice', side_effect=UserError('Invoice setup failed')):
                wizard.action_register()
        self.assertFalse(booking.payment_ids)
        self.assertFalse(booking.invoice_ids)

    def test_five_mm_upgrade_recalculates_editable_jobs_and_preserves_locked_jobs(self):
        sheet = self.sheet.copy({'name': 'Kerf boundary', 'meb_sheet_length_mm': 1000, 'meb_sheet_width_mm': 1000})
        draft = self.booking(legacy_sheet_billing=False, size_unit='mm', cutting_kerf_mm=3, sheet_service_rate=50,
            line_ids=[Command.create({'length_mm': 498, 'width_mm': 1000, 'qty': 2, 'sheet_product_id': sheet.id,
                'edge_l1': False, 'edge_l2': False, 'edge_w1': False, 'edge_w2': False})])
        confirmed = draft.copy()
        confirmed.action_confirm()
        locked = draft.copy()
        locked.action_confirm()
        locked.action_create_invoice()
        self.company.meb_auto_confirm_so = False
        ordered = draft.copy()
        ordered.action_confirm()
        ordered.action_create_sale_order()
        ordered.sale_order_id.action_confirm()
        self.assertEqual(draft.sheet_service_qty, 1)
        self.assertEqual(draft.sheet_amount, 50)
        migration = Path(__file__).parents[1] / 'migrations/20.0.1.10.31/post-migrate.py'
        runpy.run_path(str(migration))['migrate'](self.env.cr, '20.0.1.10.30')
        self.env.invalidate_all()
        self.assertEqual((draft.cutting_kerf_mm, confirmed.cutting_kerf_mm), (5, 5))
        self.assertEqual((locked.cutting_kerf_mm, ordered.cutting_kerf_mm), (3, 3))
        self.assertEqual(draft.sheet_service_qty, 2)
        self.assertEqual(draft.sheet_amount, 100)
        self.assertEqual(self.env['meb.customer.booking.form'].default_get(['cutting_kerf_mm'])['cutting_kerf_mm'], 5)

    def test_cash_payment_defaults_and_credit_balances(self):
        carpenter = self.partner.copy({'name': 'Cash Carpenter', 'phone': 'cash carpenter'})
        customer_job = self.booking(carpenter_id=carpenter.id)
        carpenter_job = self.booking(carpenter_id=carpenter.id, bill_to='carpenter')
        unpaid_job = self.booking(carpenter_id=carpenter.id, bill_to='carpenter')
        for booking in customer_job | carpenter_job | unpaid_job:
            booking.action_confirm()
        cash = self.company_data['default_journal_cash']
        method = cash.inbound_payment_method_line_ids[:1]
        method.payment_account_id = cash.default_account_id
        model = self.env['meb.advance'].with_context(default_booking_id=carpenter_job.id)
        defaults = model.default_get(['booking_id', 'journal_id', 'payment_method_line_id', 'amount'])
        self.assertEqual(defaults['journal_id'], cash.id)
        self.assertEqual(defaults['payment_method_line_id'], method.id)
        self.assertEqual(defaults['amount'], carpenter_job.amount_balance)
        payment = model.create(dict(defaults, amount=100))
        payment.action_register()
        self.assertEqual(carpenter.meb_pending_billed_order_ids, carpenter_job | unpaid_job)
        self.assertEqual(carpenter_job.payment_ids.move_id.state, 'posted')
        self.assertIn(cash.default_account_id, carpenter_job.payment_ids.move_id.line_ids.account_id)
        self.assertEqual(self.partner.meb_balance, customer_job.amount_net)
        billed_total = carpenter_job.amount_net + unpaid_job.amount_net
        self.assertEqual(carpenter.meb_billed_total, billed_total)
        self.assertEqual(carpenter.meb_settled_total, 100)
        self.assertEqual(carpenter.meb_balance, billed_total - 100)
        self.assertEqual(carpenter.with_user(self.user).meb_balance, billed_total - 100)
        self.assertEqual(carpenter.meb_payment_ids, carpenter_job.payment_ids)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            model.create(dict(defaults, amount=carpenter_job.amount_net)).action_register()
        carpenter_job.action_create_invoice()
        carpenter_job.invoice_ids.action_post()
        self.assertEqual(carpenter.meb_balance, carpenter_job.invoice_ids.amount_total + unpaid_job.amount_net - 100)

    def test_booking_ledger_includes_uninvoiced_carpenter_jobs(self):
        carpenter = self.partner.copy({'name': 'Ledger Carpenter', 'phone': 'ledger carpenter'})
        job = self.booking(carpenter_id=carpenter.id, bill_to='carpenter')
        customer_job = self.booking(carpenter_id=carpenter.id)
        for booking in job | customer_job:
            booking.action_confirm()
        data = {'basis': 'bookings', 'company_id': self.company.id,
                'date_from': str(job.order_date), 'date_to': str(job.order_date)}
        report = self.env['report.meb.customer_ledger_document']
        values = report._get_report_values(carpenter.ids, data)
        self.assertEqual(values['ledger_bookings'], job | customer_job)
        html, _ = self.env['ir.actions.report']._render_qweb_html('meb.report_customer_ledger', carpenter.ids, data=data)
        self.assertIn(job.name.encode(), html)
        self.assertIn(customer_job.name.encode(), html)
        card = html_parser.fromstring(html).xpath('//table[@class="account_totals"]//td[4]')[0]
        self.assertIn(f'{job.amount_balance:,.2f}', card.text_content())
        self.assertIn(b'data-report-margin-top="10"', html)
        statement, _ = self.env['ir.actions.report']._render_qweb_html('meb.report_customer_statement', carpenter.ids)
        self.assertIn(job.name.encode(), statement)
        self.assertIn(customer_job.name.encode(), statement)
        with self.assertRaises(AccessError):
            report.with_user(self.user)._get_report_values(carpenter.ids, data)
        other = self.env['res.company'].create({'name': 'Other Balance Company'})
        self.assertEqual(carpenter.with_company(other).meb_balance, 0)

    def test_cancel_reset_and_permissions(self):
        b = self.booking()
        b.action_confirm()
        with self.assertRaises(UserError): b.action_reset_draft()
        b.inventory_ids.received_qty = 0
        with self.assertRaises(AccessError): b.with_user(self.user).action_cancel()
        b._cancel('Customer changed sizes')
        self.assertEqual(b.state, 'cancel')
        with self.assertRaises(UserError): b.line_ids[0].length_mm = 10
        b.action_reset_draft()
        self.assertEqual(b.state, 'draft')
        self.assertEqual(b.cancel_reason, 'Customer changed sizes')

    def test_company_isolation_and_public_acl(self):
        b = self.booking()
        public = self.env.ref('base.public_user')
        for model in ['meb.customer.booking.form','meb.customer.booking.form.line','meb.booking.sheet.summary','meb.booking.inventory','meb.booking.charge.line','meb.cutting.list.type','meb.rate.limit']:
            self.assertFalse(self.env[model].with_user(public).has_access('read'))
        company = self.env['res.company'].create({'name': 'MEB Other Company'})
        other_type = self.env['meb.cutting.list.type'].create({'name': 'Other', 'company_id': company.id})
        with self.assertRaises(AccessError): other_type.with_user(self.user).read(['name'])
        with self.assertRaises(UserError): b.company_id = company
        with self.assertRaises(ValidationError): self.booking(customer_phone=' ')

    def test_multicompany_booking_requires_active_company(self):
        other = self.env['res.company'].create({'name': 'MEB Second Company'})
        kind = self.env['meb.cutting.list.type'].create({'name': 'Second Company List', 'company_id': other.id})
        operator = new_test_user(self.env, login='meb_multicompany', groups='base.group_user,meb.group_meb_user',
            company_id=self.company.id, company_ids=[Command.set([self.company.id, other.id])])
        model = self.env['meb.customer.booking.form'].with_user(operator).with_context(allowed_company_ids=[self.company.id])
        vals = {'company_id': other.id, 'customer_name': 'Multi-company Customer', 'customer_phone': 'multi-company 555',
            'cutting_list_type_id': kind.id, 'edging_product_id': self.edging.id, 'bill_to': 'customer',
            'line_ids': [Command.create({'length_in': 40, 'width_in': 20, 'sheet_product_id': self.sheet.id})],
            'charge_line_ids': [Command.create({'product_id': self.charge.id})]}
        self.assertEqual(model._fields['company_id'].domain(model), [('id', 'in', [self.company.id])])
        with self.assertRaisesRegex(UserError, 'top-right company switcher'), self.env.cr.savepoint():
            model.create(vals)
        active = model.with_context(allowed_company_ids=[other.id])
        booking = active.create(vals)
        self.assertEqual(booking.company_id, other)
        for rows in (booking.line_ids, booking.sheet_summary_ids, booking.charge_line_ids):
            self.assertEqual(rows.company_id, other)
        self.assertGreater(booking.amount_net, 0)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            booking.with_context(allowed_company_ids=[self.company.id]).line_ids.read(['length_mm'])

    def test_child_company_comes_from_booking(self):
        other = self.env['res.company'].create({'name': 'Stale Default Company'})
        booking = self.booking().with_user(self.user).with_context(allowed_company_ids=[self.company.id])
        for model_name, vals in (
            ('meb.customer.booking.form.line', {'length_mm': 254, 'width_mm': 127, 'sheet_product_id': self.sheet.id}),
            ('meb.booking.charge.line', {'product_id': self.charge.id}),
        ):
            row = booking.env[model_name].with_context(default_company_id=other.id).create({
                'booking_id': booking.id, 'company_id': other.id, **vals})
            self.assertEqual(row.company_id, booking.company_id)
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                row.company_id = other

    def test_partner_codes_matching_csv_and_reports(self):
        b = self.booking(partner_id=False)
        self.assertTrue(self.partner.ref)
        self.assertIn(self.partner, b.suggested_partner_ids)
        b.suggested_partner_id = self.partner
        b.action_use_suggested_partner()
        self.assertEqual(b.partner_id, self.partner)
        b.line_ids[0].panel_name = '=SUM(A1)'
        self.assertIn("'=SUM(A1)", b._csv_data())
        html, _ = self.env['ir.actions.report']._render_qweb_html('meb.report_cutlist', b.ids)
        self.assertIn(b.name.encode(), html)
        self.assertNotIn(b'Net booking amount', html)
        receipt, _ = self.env['ir.actions.report']._render_qweb_html('meb.report_booking', b.ids)
        self.assertIn(b'Net Balance:', receipt)

    def test_booking_automatically_registers_contacts(self):
        carpenter = self.env['res.partner'].with_user(self.user).with_context(
            default_category_id=[Command.link(self.env.ref('meb.partner_tag_carpenter').id)],
            default_company_id=self.company.id).name_create('New Booking Carpenter')[0]
        vals = {'customer_name': 'New Booking Customer', 'customer_phone': 'shop 555 ext 7',
            'customer_address': 'Shop Street', 'partner_id': False, 'carpenter_id': carpenter,
            'cutting_list_type_id': self.kind.id, 'edging_product_id': self.edging.id}
        booking = self.env['meb.customer.booking.form'].with_user(self.user).create(vals)
        customer = booking.partner_id
        self.assertEqual(customer.name, vals['customer_name'])
        self.assertEqual(customer.phone, vals['customer_phone'])
        self.assertEqual(customer.street, 'Shop Street')
        self.assertEqual(customer.company_id, self.company)
        self.assertFalse(customer.with_user(self.user).has_access('unlink'))
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env.ref('base.user_admin').partner_id.with_user(self.user).write({'phone': 'not allowed'})
        self.assertIn(self.env.ref('meb.partner_tag_customer'), customer.category_id)
        self.assertIn(self.env.ref('meb.partner_tag_carpenter'), booking.carpenter_id.category_id)
        self.assertTrue(customer.ref)
        again = self.env['meb.customer.booking.form'].with_user(self.user).create(vals)
        self.assertEqual(again.partner_id, customer)
        booking.write({'customer_phone': 'job-specific number', 'customer_address': 'Job Site'})
        self.assertEqual(customer.phone, 'shop 555 ext 7')
        self.assertEqual(customer.street, 'Shop Street')
        new_contact = self.env['res.partner'].create({'name': 'Quick Created Customer'})
        unsaved = self.env['meb.customer.booking.form'].new({
            'partner_id': new_contact.id, 'customer_phone': 'previous customer',
            'customer_address': 'Previous Address'})
        unsaved._onchange_partner()
        self.assertFalse(unsaved.customer_phone)
        self.assertFalse(unsaved.customer_address)
        quick = self.booking(partner_id=new_contact.id, customer_name=new_contact.name,
                             customer_phone='quick 123', customer_address='New Address')
        self.assertEqual(quick.partner_id.phone, 'quick 123')
        self.assertEqual(quick.partner_id.street, 'New Address')
        self.assertIn(self.env.ref('meb.partner_tag_customer'), quick.partner_id.category_id)

    def test_customer_registration_matches_and_portal_review(self):
        duplicate = self.partner.copy({'name': 'Other Person'})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.booking(partner_id=False)
        duplicate.unlink()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.booking(partner_id=False, customer_name='Different Person')
        pending = self.booking(partner_id=False, customer_name='Portal Customer',
                               customer_phone='portal 555', source='portal')
        self.assertFalse(pending.partner_id)
        pending.action_confirm()
        self.assertEqual(pending.partner_id.name, 'Portal Customer')
        self.assertEqual(pending.state, 'confirmed')
        default = self.partner.copy({'name': 'Counter Customer', 'phone': 'counter 555'})
        self.company.meb_default_partner_id = default
        booking = self.booking(partner_id=default.id, customer_name='Named Walk-in', customer_phone='walk-in 555')
        self.assertNotEqual(booking.partner_id, default)
        self.assertEqual(booking.partner_id.name, 'Named Walk-in')

    def test_carpenter_portal_phone_is_not_a_customer_identity(self):
        carpenter = self.partner.copy({'name': 'Direct Carpenter', 'phone': 'shared carpenter 555'})
        self.partner.copy({'name': 'Unrelated Customer', 'phone': carpenter.phone})
        jobs = self.env['meb.customer.booking.form']
        for name in ('Kitchen Reference', 'Wardrobe Reference'):
            booking = self.booking(source='carpenter_portal', partner_id=False, customer_name=name,
                customer_phone=carpenter.phone, carpenter_id=carpenter.id, bill_to='carpenter')
            self.assertEqual(booking.partner_id.name, name)
            self.assertFalse(booking.partner_id.phone)
            self.assertFalse(booking.suggested_partner_ids)
            self.assertEqual(booking.billing_partner_id, carpenter)
            booking.action_confirm()
            jobs |= booking
        first = jobs[0]
        first.action_continue_as_project()
        carpenter.phone = 'updated carpenter 777'
        followup = self.env[first._name].browse(first.action_add_job_inline())
        self.assertEqual(followup.customer_phone, carpenter.phone)
        self.assertEqual(followup.partner_id, first.partner_id)
        self.assertFalse(followup.partner_id.phone)
        followup._onchange_partner()
        self.assertEqual(followup.customer_phone, carpenter.phone)
        self.assertFalse(followup.suggested_partner_ids)

    def test_contact_order_details_and_links(self):
        carpenter = self.env['res.partner'].create({'name': 'Order Carpenter'})
        second_carpenter = carpenter.copy({'name': 'Other Carpenter'})
        other = self.partner.copy({'name': 'Other Customer', 'phone': 'other 555'})
        first = self.booking(carpenter_id=carpenter.id)
        second = self.booking(partner_id=other.id, customer_name=other.name, carpenter_id=carpenter.id)
        third = self.booking(carpenter_id=second_carpenter.id)
        self.assertEqual(set(self.partner.meb_order_carpenter_ids.ids), {carpenter.id, second_carpenter.id})
        self.assertEqual(set(carpenter.meb_order_customer_ids.ids), {self.partner.id, other.id})
        self.assertEqual(set(carpenter.meb_carpenter_booking_ids.ids), {first.id, second.id})
        self.assertEqual(set(self.partner.meb_customer_booking_ids.ids), {first.id, third.id})
        self.assertEqual(first.with_user(self.user).action_view_booking()['res_id'], first.id)
        for xmlid, contact in [('action_customers', self.partner), ('action_carpenters', carpenter)]:
            action = self.env.ref('meb.' + xmlid)
            self.assertIn(contact, self.env['res.partner'].search(ast.literal_eval(action.domain)))
            self.assertIn(self.env.ref('meb.view_partner_meb_form'), action.view_ids.view_id)
        form = html_parser.fromstring(self.env.ref('meb.view_partner_meb_form').get_combined_arch())
        self.assertEqual(form.xpath('//sheet/notebook/page/@name')[:2], ['meb_customer_record', 'meb_carpenter_jobs'])
        for field in ('meb_customer_order_ids', 'meb_carpenter_order_ids'):
            grid = form.xpath(f'//field[@name="{field}"]/list')[0]
            self.assertTrue({'order_job_count', 'order_panels', 'order_total', 'order_received', 'order_balance'} <= set(grid.xpath('field/@name')))
            self.assertTrue(grid.xpath('button[@name="action_view_booking"]'))

    def test_carpenter_customers_partial_payments_and_statement(self):
        carpenter = self.env['res.partner'].create({'name': 'Ali Carpenter', 'phone': '123',
            'category_id': [Command.link(self.env.ref('meb.partner_tag_carpenter').id)]})
        other_customer = self.partner.copy({'name': 'Separate Customer', 'phone': '456'})
        first = self.booking(carpenter_id=carpenter.id, bill_to='carpenter', job_detail='Kitchen for first customer')
        second = self.booking(partner_id=other_customer.id, customer_name=other_customer.name,
                              carpenter_id=carpenter.id, bill_to='carpenter', job_detail='Private second job')
        for booking in first | second:
            booking.action_confirm()
        first.action_complete_work()
        self.assertTrue(first.work_done)
        self.assertEqual(first.payment_status, 'unpaid')
        journal = self.company_data['default_journal_bank']
        method = journal.inbound_payment_method_line_ids[:1]
        method.payment_account_id = self.company_data['default_account_assets']
        for amount, payer in [(100, self.partner), (50, carpenter)]:
            self.env['meb.advance'].create({'booking_id': first.id, 'amount': amount, 'paid_by_id': payer.id,
                'journal_id': journal.id, 'payment_method_line_id': method.id}).action_register()
        self.assertEqual(first.amount_received, 150)
        self.assertEqual(first.payment_status, 'partial')
        self.assertEqual(first.payment_ids.partner_id, carpenter)
        self.assertEqual(set(first.payment_ids.meb_paid_by_id.ids), {self.partner.id, carpenter.id})
        self.assertEqual(second.amount_received, 0)
        self.assertEqual(set(carpenter.meb_carpenter_booking_ids.ids), {first.id, second.id})
        self.assertEqual(self.partner.meb_customer_booking_ids, first)
        self.assertEqual(other_customer.meb_customer_booking_ids, second)
        self.assertEqual(carpenter.meb_booking_count, 2)
        first.action_create_invoice()
        second.action_create_invoice()
        self.assertEqual(first.sale_order_id.partner_id, carpenter)
        self.assertEqual(first.invoice_ids.partner_id, carpenter)
        (first | second).invoice_ids.action_post()
        self.assertAlmostEqual(first.invoice_ids.amount_residual, first.amount_net - 150)
        self.assertEqual(second.invoice_ids.amount_residual, second.amount_net)
        self.assertEqual(first.amount_received, 150)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            first.bill_to = 'customer'
        statement, _ = self.env['ir.actions.report']._render_qweb_html('meb.report_customer_statement', self.partner.ids)
        self.assertIn(b'Kitchen for first customer', statement)
        self.assertIn(b'Ali Carpenter', statement)
        self.assertNotIn(b'Private second job', statement)
        self.assertIn(b'Booking payments', statement)
        self.assertFalse(first.copy().work_done)
        self.env.invalidate_all()
        self.assertEqual(first.with_user(self.user).amount_received, 150)
        self.assertFalse(self.env['account.payment'].with_user(self.user).has_access('read'))
        staff_statement, _ = self.env['ir.actions.report'].with_user(self.user)._render_qweb_html(
            'meb.report_customer_statement', self.partner.ids)
        self.assertIn(b'Kitchen for first customer', staff_statement)

    def test_booking_count_counts_a_contact_once_when_both_roles_match(self):
        self.booking(carpenter_id=self.partner.id, bill_to='carpenter')
        self.assertEqual(self.partner.meb_booking_count, 1)

    def test_explicit_customer_billing_and_change_before_payment(self):
        booking = self.booking()
        self.assertEqual(booking.billing_partner_id, self.partner)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            booking.bill_to = 'carpenter'
        carpenter = self.partner.copy({'name': 'Billing Carpenter'})
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            booking.billing_partner_id = carpenter
        booking.action_confirm()
        booking.action_create_sale_order()
        booking.write({'carpenter_id': carpenter.id, 'bill_to': 'carpenter'})
        self.assertTrue(booking.sale_order_outdated)
        booking.action_update_sale_order()
        self.assertEqual(booking.sale_order_id.partner_id, carpenter)
        self.assertFalse(booking.sale_order_outdated)
        with self.assertRaises(AccessError):
            booking.write({'work_done': True})

    def test_free_format_phone_and_booking_form_without_email(self):
        for phone in ['123', '0300 123-4567', '+44 (20) 1234', 'local extension 7']:
            booking = self.booking(customer_phone=phone)
            self.assertEqual(booking.customer_phone, phone)
        view = self.env.ref('meb.view_booking_form')
        self.assertNotIn('name="customer_email"', view.arch_db)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.booking(customer_phone=' ')

    def test_upgrade_keeps_completed_jobs_and_phone_matches(self):
        self.partner.phone = '123'
        booking = self.booking(customer_phone='123')
        booking._set_state('done')
        self.env.flush_all()
        self.env.cr.execute("UPDATE res_partner SET meb_phone = 'old-normalized-phone' WHERE id = %s", [self.partner.id])
        self.env.cr.execute("UPDATE meb_customer_booking_form SET customer_phone_sanitized = 'old-normalized-phone' WHERE id = %s", [booking.id])
        migration = Path(__file__).parents[1] / 'migrations/20.0.1.2.0/post-migrate.py'
        runpy.run_path(str(migration))['migrate'](self.env.cr, '20.0.1.1.1')
        self.env.invalidate_all()
        self.assertTrue(booking.work_done)
        self.assertEqual(booking.billing_partner_id, self.partner)
        self.assertEqual(booking.customer_phone, '123')
        self.assertEqual(booking.customer_phone_sanitized, '123')
        self.assertEqual(self.partner.meb_phone, '123')
        self.assertIn(self.partner, booking.suggested_partner_ids)

    def test_manual_sheet_service_and_edging_reach_invoice(self):
        products = {}
        for kind, action_name, price in [('edging', 'action_edging', 20), ('sheet', 'action_sheets', 350)]:
            action = self.env.ref('meb.' + action_name)
            view = self.env.ref('meb.view_' + kind + '_type_form')
            self.assertIn(view, action.view_ids.view_id)
            form = Form(self.env['product.product'].with_context(ast.literal_eval(action.context)), view=view)
            form.name = 'Configured ' + kind
            if kind == 'edging':
                form.list_price = price
            if kind == 'sheet':
                self.assertEqual(form.meb_sheet_length_in, 96)
                self.assertEqual(form.meb_sheet_width_in, 48)
                self.assertEqual(form.meb_sheet_length_mm, 2438.4)
                self.assertEqual(form.meb_sheet_width_cm, 121.92)
                form.meb_sheet_length_in = 80
                form.meb_sheet_width_in = 40
            products[kind] = form.save()
            products[kind].write({'taxes_id': [Command.clear()],
                'property_account_income_id': self.company_data['default_account_revenue'].id})
        edging, sheet = products['edging'], products['sheet']
        self.assertEqual(edging.uom_id, self.env.ref('uom.product_uom_foot'))
        self.assertEqual(sheet.uom_id, self.env.ref('uom.product_uom_unit'))
        vals = {'legacy_sheet_billing': False, 'sheet_service_rate': 350, 'edging_product_id': edging.id, 'sheet_waste_pct': 0, 'cutting_kerf_mm': 0,
                'edging_allowance_mm': 0, 'edging_round_ft': 'none',
                'line_ids': [Command.create({'length_in': 40, 'width_in': 20, 'qty': 5, 'sheet_product_id': sheet.id})]}
        booking = self.booking(**vals)
        self.assertEqual(booking.edging_qty, 50)
        self.assertEqual(booking.edging_rate, 20)
        self.assertEqual(booking.edging_amount, 1000)
        self.assertEqual(booking.sheet_summary_ids.qty, 2)
        self.assertEqual(booking.sheet_summary_ids.rate, 0)
        self.assertEqual(booking.sheet_amount, 700)
        self.assertEqual(booking.amount_net, 1700)
        booking.action_confirm()
        booking.action_create_invoice()
        invoice = booking.invoice_ids
        edge_line = invoice.invoice_line_ids.filtered(lambda l: l.product_id == edging)
        sheet_line = invoice.invoice_line_ids.filtered(lambda l: l.product_id == self.env.ref('meb.product_workshop_service'))
        self.assertEqual((edge_line.quantity, edge_line.price_unit, edge_line.price_subtotal), (50, 20, 1000))
        self.assertEqual(edge_line.product_uom_id, self.env.ref('uom.product_uom_foot'))
        self.assertEqual((sheet_line.quantity, sheet_line.price_unit, sheet_line.price_subtotal), (2, 350, 700))
        self.assertEqual(invoice.amount_untaxed, 1700)
        edging.list_price = 25
        sheet.list_price = 500
        self.assertEqual(booking.amount_net, 1700)
        self.assertEqual(invoice.amount_untaxed, 1700)
        self.assertEqual(self.booking(**vals).amount_net, 1950)

    def test_invalid_catalog_prices_and_billing_units(self):
        for product in self.edging | self.sheet:
            for price in (-1, float('inf')):
                with self.assertRaises(ValidationError), self.env.cr.savepoint():
                    product.list_price = price
        for product in self.edging | self.sheet:
            unit = self.env.ref('uom.product_uom_unit' if product == self.edging else 'uom.product_uom_foot')
            wrong_unit = product.copy({'uom_id': unit.id})
            booking = self.booking(edging_product_id=wrong_unit.id) if product == self.edging else self.booking(
                line_ids=[Command.create({'length_in': 40, 'width_in': 20, 'sheet_product_id': wrong_unit.id})])
            booking.action_confirm()
            with self.assertRaisesRegex(UserError, 'unit'), self.env.cr.savepoint():
                booking.action_create_sale_order()
        booking = self.booking()
        booking.action_confirm()
        booking.action_create_sale_order()
        line = booking.sale_order_id.order_line.filtered(lambda l: l.meb_source == 'edging')
        line.product_uom_id = self.env.ref('uom.product_uom_unit')
        self.assertFalse(booking._sale_matches())
        with self.assertRaises(UserError):
            booking.action_create_invoice()

    def test_customer_ledger_opening_receipts_and_scope(self):
        opening = self.env['account.move'].create({'date': '2026-01-01',
            'journal_id': self.company_data['default_journal_misc'].id,
            'line_ids': [Command.create({'partner_id': self.partner.id,
                'account_id': self.company_data['default_account_receivable'].id, 'debit': 100}),
                Command.create({'account_id': self.company_data['default_account_revenue'].id, 'credit': 100})]})
        opening.action_post()
        booking = self.booking()
        booking.action_confirm()
        booking.action_create_invoice()
        invoice = booking.invoice_ids
        invoice.write({'invoice_date': '2026-01-10', 'date': '2026-01-10'})
        invoice.action_post()
        journal = self.company_data['default_journal_bank']
        method = journal.inbound_payment_method_line_ids[:1]
        method.payment_account_id = self.company_data['default_account_assets']
        self.env['meb.advance'].create({'booking_id': booking.id, 'amount': 50, 'date': '2026-01-11',
            'journal_id': journal.id, 'payment_method_line_id': method.id}).action_register()
        data = {'date_from': '2026-01-06', 'date_to': '2026-01-31', 'company_id': self.company.id, 'basis': 'posted'}
        report = self.env['report.meb.customer_ledger_document']
        statement = report._get_report_values(self.partner.ids, data)['statements'][0]
        self.assertEqual(statement['opening'], 100)
        self.assertEqual(statement['debit'], invoice.amount_total)
        self.assertEqual(statement['credit'], 50)
        self.assertEqual(statement['closing'], 100 + invoice.amount_total - 50)
        self.assertEqual(len(statement['entries']), 2)
        other = self.partner.copy({'name': 'Other Customer'})
        empty = report._get_report_values(other.ids, data)['statements'][0]
        self.assertEqual(empty['closing'], 0)
        self.assertFalse(empty['entries'])
        lines_model = type(self.env['account.move.line'])
        with patch.object(lines_model, 'search', autospec=True, side_effect=lines_model.search) as search, \
                patch.object(lines_model, '_read_group', autospec=True, side_effect=lines_model._read_group) as read_group:
            statements = report._get_report_values((self.partner | other).ids, data)['statements']
            self.assertEqual(search.call_count, 1)
            self.assertEqual(read_group.call_count, 1)
        self.assertEqual([item['closing'] for item in statements], [statement['closing'], 0])
        html, _ = self.env['ir.actions.report']._render_qweb_html('meb.report_customer_ledger', self.partner.ids, data=data)
        self.assertIn(b'Opening Balance', html)
        self.assertIn(b'Closing Balance:', html)
        self.assertIn(invoice.name.encode(), html)
        with self.assertRaises(AccessError):
            report.with_user(self.user)._get_report_values(self.partner.ids, data)
        with self.assertRaises(ValidationError):
            report._get_report_values(self.partner.ids, dict(data, date_from='2026-02-01'))
        wizard = self.env['meb.customer.ledger'].create({'partner_id': self.partner.id,
            **{key: data[key] for key in ('company_id', 'date_from', 'date_to')}})
        self.assertEqual(wizard.action_print()['report_name'], 'meb.customer_ledger_document')

    def test_meb_reports_share_the_supplied_module_logo(self):
        booking = self.booking(size_unit='mm', line_ids=[Command.create({
            'length': 600, 'width': 300, 'sheet_product_id': self.sheet.id})])
        booking.action_confirm()
        journal = self.company_data['default_journal_bank']
        method = journal.inbound_payment_method_line_ids[:1]
        method.payment_account_id = self.company_data['default_account_assets']
        self.env['meb.advance'].create({'booking_id': booking.id, 'amount': 100,
            'journal_id': journal.id, 'payment_method_line_id': method.id}).action_register()
        booking.action_create_invoice()
        self.company.report_footer = '<p>Receipt footer retained</p>'
        report = self.env['ir.actions.report']
        logo = report._meb_logo_data_uri()
        self.assertTrue(logo.startswith('data:image/png;base64,'))
        ledger_data = {'company_id': self.company.id, 'date_from': '2026-01-01', 'date_to': '2026-12-31', 'basis': 'account'}
        for name, records, data in [
            ('meb.report_booking', booking, None), ('meb.report_cutlist', booking, None),
            ('meb.report_invoice', booking.invoice_ids, None),
            ('meb.report_customer_statement', self.partner, None),
            ('meb.report_customer_ledger', self.partner, ledger_data),
            ('account.action_report_payment_receipt', booking.payment_ids, None),
        ]:
            html, _ = report._render_qweb_html(name, records.ids, data=data)
            self.assertTrue(html_parser.fromstring(html).xpath('//img[@src="%s"]' % logo), name)
            self.assertNotIn(b'/meb/static/description/report_logo.svg', html)
            if name == 'account.action_report_payment_receipt':
                self.assertIn(b'Receipt footer retained', html)
        ordinary = booking.payment_ids.copy({'meb_booking_id': False})
        html, _ = report._render_qweb_html('account.action_report_payment_receipt', ordinary.ids)
        self.assertNotIn(logo.encode(), html)
        self.assertIn(b'Receipt footer retained', html)

    def test_ledger_wizard_options_keep_partner_without_url_docids(self):
        carpenter = self.partner.copy({'name': 'Wizard Carpenter'})
        booking = self.booking(carpenter_id=carpenter.id, bill_to='carpenter')
        booking.action_confirm()
        report = self.env['ir.actions.report']
        for contact in self.partner | carpenter:
            wizard = self.env['meb.customer.ledger'].create({'partner_id': contact.id,
                'company_id': self.company.id, 'date_from': booking.order_date, 'date_to': booking.order_date})
            action = wizard.action_print()
            self.assertEqual(action['data']['partner_ids'], contact.ids)
            html, _ = report._render_qweb_html('meb.report_customer_ledger', None, data=action['data'])
            self.assertIn(contact.name.encode(), html)
            self.assertIn(booking.name.encode(), html)
            self.assertIn(b'Bookings and Jobs', html)
            self.assertIn(b'Billed To', html)
            card = html_parser.fromstring(html).xpath('//table[@class="account_totals"]//td[4]')[0]
            owed = booking.amount_balance if contact == carpenter else 0
            self.assertIn(f'{owed:,.2f}', card.text_content())
            empty = dict(action['data'], date_from='2000-01-01', date_to='2000-01-02')
            html, _ = report._render_qweb_html('meb.report_customer_ledger', None, data=empty)
            self.assertIn(contact.name.encode(), html)
            self.assertIn(b'No confirmed jobs', html)
            posted = dict(action['data'], basis='posted')
            html, _ = report._render_qweb_html('meb.report_customer_ledger', None, data=posted)
            self.assertIn(b'General Ledger', html)
            self.assertIn(contact.name.encode(), html)
        model = self.env['report.meb.customer_ledger_document']
        for ids in ([], ['55'], [False]):
            with self.assertRaises(ValidationError):
                model._get_report_values(None, {'partner_ids': ids})

    def test_receipt_omits_unused_input_panel_column(self):
        booking = self.booking()
        report = self.env['ir.actions.report']
        html, _ = report._render_qweb_html('meb.report_booking', booking.ids)
        self.assertNotIn(b'Input Panel', html)
        table = html_parser.fromstring(html).xpath('//table[@class="panel_table"]')[0]
        self.assertNotIn('Type', table.xpath('.//thead/tr[1]/th/text()'))
        self.assertEqual(len(table.xpath('.//tr[@class="panel_row"][1]/td')), 10)
        booking.line_ids[0].panel_name = 'Door'
        html, _ = report._render_qweb_html('meb.report_booking', booking.ids)
        self.assertIn(b'Door', html)
        self.assertNotIn(b'Input Panel', html)
        table = html_parser.fromstring(html).xpath('//table[@class="panel_table"]')[0]
        self.assertEqual(len(table.xpath('.//tr[@class="panel_row"][1]/td')), 11)

    def test_reference_bill_and_standard_invoice_templates(self):
        booking = self.booking()
        report = self.env['ir.actions.report']
        html, _ = report._render_qweb_html('meb.report_booking', booking.ids)
        for label in [b'Size in Inches', b'Length Edging', b'Width Edging', b'Net Balance:']:
            self.assertIn(label, html)
        public, _ = report._render_qweb_html('meb.report_cutlist', booking.ids, data={'public_booking': True})
        self.assertNotIn(b'Net Balance:', public)
        self.assertNotIn(b'bill_charges"', public)
        booking.action_confirm()
        booking.action_create_invoice()
        invoice = booking.invoice_ids
        native, _ = report._render_qweb_html('account.account_invoices', invoice.ids)
        self.assertIn(b'panel_table', native)
        self.assertIn(b'Net Balance:', native)
        invoice.invoice_date = booking.order_date
        invoice.action_post()
        self.assertEqual(self.env['account.move.send']._get_default_pdf_report_id(invoice), self.env.ref('meb.report_invoice'))
        self.assertTrue(invoice._is_action_report_available(self.env.ref('meb.report_invoice')))
        custom, _ = report._render_qweb_html('meb.report_invoice', invoice.ids)
        self.assertIn(invoice.name.encode(), custom)
        self.assertIn(b'Taxes:', custom)
        for name in ('account.account_invoices', 'account.account_invoices_without_payment'):
            with patch.object(IrActionsReport, '_render_qweb_pdf_prepare_streams', return_value={}) as render:
                report._render_qweb_pdf_prepare_streams(name, {}, invoice.ids)
                self.assertEqual(render.call_args.args[0], 'meb.report_invoice')
        ordinary = self.env['account.move'].create({'move_type': 'out_invoice', 'partner_id': self.partner.id,
            'invoice_line_ids': [Command.create({'product_id': self.charge.id, 'quantity': 1, 'price_unit': 20})]})
        default_html, _ = report._render_qweb_html('account.account_invoices', ordinary.ids)
        self.assertNotIn(b'panel_table', default_html)
        self.assertEqual(self.env['account.move.send']._get_default_pdf_report_id(ordinary), self.env.ref('account.account_invoices'))
        self.assertFalse(ordinary._is_action_report_available(self.env.ref('meb.report_invoice')))
        for moves in (ordinary, ordinary | invoice):
            with patch.object(IrActionsReport, '_render_qweb_pdf_prepare_streams', return_value={}) as render:
                report._render_qweb_pdf_prepare_streams('account.account_invoices', {}, moves.ids)
                self.assertEqual(render.call_args.args[0], 'account.account_invoices')

    def test_invoice_edging_directions(self):
        flags = ('edge_l1', 'edge_l2', 'edge_w1', 'edge_w2')
        booking = self.booking(line_ids=[Command.create({
            'sequence': index, 'sheet_product_id': self.sheet.id, 'length_in': 40, 'width_in': 20,
            'qty': 1, **{flag: flag == active for flag in flags}}) for index, active in enumerate(flags)])
        booking.action_confirm()
        booking.action_create_invoice()
        for name in ('meb.report_invoice', 'account.account_invoices', 'account.account_invoices_without_payment'):
            html, _ = self.env['ir.actions.report']._render_qweb_html(name, booking.invoice_ids.ids)
            table = html_parser.fromstring(html).xpath('//table[@class="panel_table"]')[0]
            self.assertEqual([text.strip() for text in table.xpath('.//thead/tr[2]/th/text()')][2:6],
                             ['Len-1', 'Len-2', 'Wid-1', 'Wid-2'])
            rows = table.xpath('.//tr[@class="panel_row"]')
            self.assertEqual(len(rows), 4)
            for index, row in enumerate(rows):
                self.assertEqual([bool(cell.text_content().strip()) for cell in row.xpath('./td')[3:7]],
                                 [edge == index for edge in range(4)])
