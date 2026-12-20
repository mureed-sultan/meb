from odoo import Command
from odoo.tests import HttpCase, tagged
from odoo.addons.web.tests.test_js import HootCommon, unit_test_error_checker
from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install', 'meb', 'meb_browser')
class TestMebBrowser(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids = [Command.link(cls.env.ref('meb.group_meb_manager').id)]

    def _picker_projects(self):
        booking = self._cutting_booking()
        booking.partner_id.name = 'Picker Customer'
        carpenter = self.env['res.partner'].create({'name': 'Picker Carpenter',
            'category_id': [Command.link(self.env.ref('meb.partner_tag_carpenter').id)]})
        project = self.env['meb.project'].create({'title': 'Active Kitchen',
            'partner_id': booking.partner_id.id, 'carpenter_id': carpenter.id})
        booking.write({'project_id': project.id, 'carpenter_id': carpenter.id, 'bill_to': 'carpenter'})
        booking.line_ids.write({'length': 20, 'width': 10})
        booking.action_confirm()
        project.copy({'title': 'Other Customer Kitchen', 'partner_id': booking.partner_id.copy({'name': 'Different Customer'}).id})
        project.copy({'title': 'Other Carpenter Kitchen', 'carpenter_id': carpenter.copy({'name': 'Different Carpenter'}).id})
        closed = project.copy({'title': 'Closed Kitchen'})
        self.env.cr.execute('UPDATE meb_project SET is_closed=TRUE WHERE id=%s', [closed.id])
        other = self.env['res.company'].create({'name': 'Picker Other Company'})
        project.with_company(other).copy({'title': 'Other Company Kitchen', 'company_id': other.id})
        return booking, project

    def test_continue_booking_adds_job_inside_same_order(self):
        booking, project = self._picker_projects()
        before = booking._commercial_hash(), booking.line_ids.length_mm
        self.start_tour('/odoo/action-meb.action_bookings/new', 'meb_continue_project', login='admin', timeout=150)
        project.invalidate_recordset()
        jobs = project.booking_ids.sorted('id')
        self.assertEqual(jobs.mapped('job_number'), [1, 2])
        self.assertEqual(jobs.mapped('size_unit'), ['inch', 'cm'])
        self.assertEqual(jobs.line_ids.mapped('length_mm'), [508, 200])
        self.assertEqual((booking._commercial_hash(), booking.line_ids.length_mm), before)
        visible = self.env[booking._name].search([('partner_id', '=', booking.partner_id.id), ('is_job', '=', False)])
        self.assertEqual(visible, booking)
        self.assertEqual(booking.order_total, sum(jobs.mapped('amount_due')))

    def test_continue_earlier_booking_without_project(self):
        booking = self._cutting_booking()
        booking.partner_id.name = 'Picker Customer'
        carpenter = self.env['res.partner'].create({'name': 'Picker Carpenter',
            'category_id': [Command.link(self.env.ref('meb.partner_tag_carpenter').id)]})
        booking.write({'carpenter_id': carpenter.id, 'bill_to': 'carpenter', 'job_detail': 'Earlier Kitchen'})
        booking.action_confirm()
        separate = booking.copy({'job_detail': 'Separate Wardrobe'})
        booking.copy({'partner_id': booking.partner_id.copy({'name': 'Other Customer'}).id,
                      'job_detail': 'Wrong Customer'})
        cancelled = booking.copy({'job_detail': 'Cancelled Kitchen'})
        cancelled._set_state('cancel')
        before = booking._commercial_hash(), booking.amount_net, booking.amount_balance
        self.start_tour('/odoo/action-meb.action_bookings/new', 'meb_continue_earlier_booking', login='admin', timeout=150)
        booking.invalidate_recordset()
        self.assertEqual(len(booking.order_job_ids), 2)
        self.assertEqual((booking._commercial_hash(), booking.amount_net, booking.amount_balance), before)
        self.assertFalse(separate.project_id)

    def test_mobile_continue_earlier_booking(self):
        self.browser_size = '390x844'
        self.touch_enabled = True
        self.test_continue_earlier_booking_without_project()

    def test_keep_editing_unsaved_booking(self):
        booking, _ = self._picker_projects()
        self.start_tour('/odoo/action-meb.action_bookings/new', 'meb_keep_new_booking', login='admin', timeout=150)
        self.assertEqual(self.env[booking._name].search_count([('partner_id', '=', booking.partner_id.id)]), 1)

    def test_mobile_project_picker(self):
        self.browser_size = '390x844'
        self.touch_enabled = True
        booking, _ = self._picker_projects()
        booking.job_detail = 'Active Kitchen'
        self.env.ref('meb.action_bookings').context = repr({
            'default_carpenter_id': booking.carpenter_id.id, 'default_partner_id': booking.partner_id.id})
        self.start_tour('/odoo/action-meb.action_bookings/new', 'meb_mobile_project_picker', login='admin', timeout=150)

    def _cutting_booking(self):
        partner = self.env['res.partner'].create({'name': 'Keyboard Customer', 'phone': '123'})
        return self.env['meb.customer.booking.form'].create({
            'partner_id': partner.id, 'customer_name': partner.name, 'customer_phone': partner.phone, 'bill_to': 'customer',
            'cutting_list_type_id': self.env.ref('meb.type_kitchen').id,
            'edging_product_id': self.env.ref('meb.product_edging').id,
            'line_ids': [Command.create({'length_in': 40, 'width_in': 20,
                                        'sheet_product_id': self.env.ref('meb.product_sheet').id})],
        })

    def test_backend_keyboard(self):
        booking = self._cutting_booking()
        self.start_tour('/odoo/action-meb.action_bookings/%s' % booking.id,
                        'meb_backend_keyboard', login='admin', timeout=150)
        booking.invalidate_recordset()
        booking.line_ids.invalidate_recordset()
        self.assertEqual(booking.line_ids.length_mm, 1270)
        self.assertEqual(booking.line_ids.length, 50)

    def test_toolbar_status_and_full_sheet_tabs(self):
        self.env.ref('base.user_admin').group_ids = [Command.link(self.env.ref('account.group_account_invoice').id)]
        booking = self._cutting_booking()
        booking.sheet_service_rate = 100
        self.assertEqual(booking.cutting_kerf_mm, 5)
        self.start_tour('/odoo/action-meb.action_bookings/%s' % booking.id,
                        'meb_toolbar_status_and_sheet_tabs', login='admin', timeout=150)

    def test_accordion_uses_booking_form_controls(self):
        booking = self._cutting_booking()
        booking.carpenter_id = self.env['res.partner'].create({'name': 'Accordion Carpenter',
            'category_id': [Command.link(self.env.ref('meb.partner_tag_carpenter').id)]})
        booking.action_confirm()
        second = self.env[booking._name].browse(booking.action_add_job_inline())
        original = booking._commercial_hash(), booking.line_ids.length_mm
        self.start_tour('/odoo/action-meb.action_bookings/%s' % booking.id,
                        'meb_accordion_booking_controls', login='admin', timeout=180)
        booking.invalidate_recordset()
        second.invalidate_recordset()
        self.assertEqual((booking._commercial_hash(), booking.line_ids.length_mm), original)
        self.assertEqual(second.job_detail, 'Second job shared editor')
        self.assertEqual(second.size_unit, 'cm')
        self.assertEqual(second.line_ids.length_mm, 200)
        self.assertEqual(second.line_ids.qty, 2)
        self.assertEqual(second.charges_amount, 50)
        self.assertEqual(second.state, 'confirmed')
        self.assertEqual(booking.order_total, booking.amount_due + second.amount_due)

    def test_mobile_accordion_uses_booking_form_controls(self):
        self.browser_size = '390x844'
        self.touch_enabled = True
        self.test_accordion_uses_booking_form_controls()

    def test_manual_service_prices_and_extra_charges(self):
        booking = self._cutting_booking()
        booking.line_ids.write({'edge_l1': False, 'edge_l2': False, 'edge_w1': False, 'edge_w2': False})
        self.start_tour('/odoo/action-meb.action_bookings/%s' % booking.id,
                        'meb_manual_services', login='admin', timeout=150)
        booking.invalidate_recordset()
        self.assertEqual(booking.sheet_amount, 375)
        self.assertEqual(booking.charges_amount, 800)
        self.assertEqual(booking.amount_net, 1175)
        self.assertEqual(booking.charge_line_ids.product_id, self.env.ref('meb.product_workshop_service'))

    def test_mobile_manual_service_prices_and_extra_charges(self):
        self.browser_size = '390x844'
        self.touch_enabled = True
        self.test_manual_service_prices_and_extra_charges()

    def test_mobile_cutting_panels(self):
        self.browser_size = '390x844'
        self.touch_enabled = True
        booking = self._cutting_booking()
        self.start_tour('/odoo/action-meb.action_bookings/%s' % booking.id,
                        'meb_mobile_cutting', login='admin', timeout=150)
        booking.invalidate_recordset()
        booking.line_ids.invalidate_recordset()
        self.assertEqual(sorted(booking.line_ids.mapped('length_mm')), [800, 1270])
        self.assertEqual(sorted(booking.line_ids.mapped('qty')), [2, 3])

    def test_cutting_sheet_defaults(self):
        sheet = self.env.ref('meb.product_sheet')
        sheet.write({'name': 'LCB', 'default_code': False})
        other = sheet.copy({'name': 'UV Sheet'})
        booking = self._cutting_booking()
        booking.line_ids.unlink()
        self.start_tour('/odoo/action-meb.action_bookings/%s' % booking.id,
                        'meb_sheet_defaults', login='admin', timeout=150)
        booking.invalidate_recordset()
        self.assertEqual([line.sheet_product_id.id for line in booking.line_ids], [sheet.id, other.id, other.id])

    def test_project_add_visit_and_close(self):
        self.env['product.product'].search([('meb_product_kind', '=', 'sheet')]).list_price = 0
        self.env.ref('meb.product_edging').list_price = 0
        self.env.company.meb_default_edging_product_id = self.env.ref('meb.product_edging')
        booking = self._cutting_booking()
        carpenter = self.env['res.partner'].create({'name': 'Project Carpenter',
            'category_id': [Command.link(self.env.ref('meb.partner_tag_carpenter').id)]})
        project = self.env['meb.project'].create({'bill_to': 'customer', 'title': 'Browser Almari',
            'partner_id': booking.partner_id.id, 'carpenter_id': carpenter.id})
        booking.write({'project_id': project.id, 'carpenter_id': carpenter.id})
        booking.action_confirm()
        path = '/odoo/action-meb.action_projects/%s' % project.id
        self.start_tour(path, 'meb_project_add_visit', login='admin', timeout=150)
        project.invalidate_recordset()
        self.assertEqual(len(project.booking_ids), 2)
        self.assertEqual(project.booking_ids.partner_id, booking.partner_id)
        self.assertEqual(project.booking_ids.carpenter_id, carpenter)
        self.start_tour(path, 'meb_project_complete', login='admin', timeout=150)
        project.invalidate_recordset()
        project.booking_ids.invalidate_recordset()
        self.assertEqual(project.state, 'closed')
        self.assertTrue(all(project.booking_ids.mapped('work_done')))

    def test_public_tour(self):
        company = self.env['website'].search([], limit=1).company_id
        company.write({'meb_public_booking': True,
                       'meb_default_edging_product_id': self.env.ref('meb.product_edging').id})
        self.env.ref('meb.product_sheet').meb_portal_published = True
        self.start_tour('/meb/booking', 'meb_public_booking', login=None, timeout=150)

    def test_booking_contacts_and_order_history(self):
        booking = self._cutting_booking()
        self.start_tour('/odoo/action-meb.action_bookings/%s' % booking.id,
                        'meb_booking_contacts', login='admin', timeout=150)
        booking.invalidate_recordset()
        self.assertEqual(booking.partner_id.name, 'New Shop Customer')
        self.assertEqual(booking.partner_id.phone, 'shop 555 ext 2')
        self.assertEqual(booking.carpenter_id.name, 'New Shop Carpenter')
        self.assertIn(self.env.ref('meb.partner_tag_customer'), booking.partner_id.category_id)
        self.assertIn(self.env.ref('meb.partner_tag_carpenter'), booking.carpenter_id.category_id)
        self.start_tour('/odoo/action-meb.action_customers',
                        'meb_customer_order_details', login='admin', timeout=150)
        self.start_tour('/odoo/action-meb.action_carpenters',
                        'meb_carpenter_order_details', login='admin', timeout=150)


@tagged('post_install', '-at_install', 'meb', 'meb_browser')
class TestMebProjectPayment(AccountTestInvoicingCommon, HttpCase):
    @classmethod
    def get_default_groups(cls):
        return super().get_default_groups() | cls.quick_ref('meb.group_meb_manager')

    def test_project_payment_screen(self):
        self.env['meb.cutting.list.type'].create({'name': 'Wardrobe', 'company_id': self.env.company.id})
        self.env.company.meb_default_edging_product_id = self.env.ref('meb.product_edging')
        self.partner_a.phone = 'project payment customer'
        project = self.env['meb.project'].create({'bill_to': 'customer', 'title': 'Browser Paid Almari',
            'partner_id': self.partner_a.id, 'carpenter_id': self.partner_b.id})
        sheet = self.env.ref('meb.product_sheet')
        sheet.list_price = 1000
        for _ in range(2):
            self.env['meb.customer.booking.form'].create({'project_id': project.id, 'sheet_service_rate': 1000,
                'line_ids': [Command.create({'length_in': 40, 'width_in': 20, 'sheet_product_id': sheet.id,
                    'edge_l1': False, 'edge_l2': False, 'edge_w1': False, 'edge_w2': False})]}).action_confirm()
        cash = self.company_data['default_journal_cash']
        cash.inbound_payment_method_line_ids[:1].payment_account_id = cash.default_account_id
        self.start_tour('/odoo/action-meb.action_projects/%s' % project.id,
                        'meb_project_payment', login=self.env.user.login, timeout=150)
        project.invalidate_recordset()
        project.booking_ids.invalidate_recordset()
        self.assertEqual(project.amount_received, 1500)
        self.assertEqual(project.amount_balance, 500)
        self.assertEqual(len(project.payment_ids), 2)


@tagged('post_install', '-at_install', 'meb', 'meb_browser')
class TestMebHoot(HootCommon):
    def test_meb_hoot(self):
        filters = self._get_hoot_module_filters({'meb'}, ['meb'])
        self.browser_js('/web/tests?headless&loglevel=2&timeout=15000' + filters, '', '', login='admin',
            timeout=240, success_signal='[HOOT] Test suite succeeded', error_checker=unit_test_error_checker)
