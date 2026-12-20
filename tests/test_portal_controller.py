import io
import json
from lxml import html
from PIL import Image
from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install', 'meb')
class TestBookingPortal(HttpCase):
    def setUp(self):
        super().setUp()
        self.company = self.env['website'].search([], limit=1).company_id
        self.company.write({'meb_public_booking': True, 'meb_rate_limit': 100,
                            'meb_default_edging_product_id': self.env.ref('meb.product_edging').id})
        self.sheet = self.env.ref('meb.product_sheet').copy({'name': 'Portal Test Sheet', 'meb_portal_published': True,
                                                          'company_id': self.company.id})
        self.kind = self.env['meb.cutting.list.type'].search([('company_id', '=', self.company.id)], limit=1)

    def payload(self, **extra):
        response = self.url_open('/meb/booking')
        self.assertEqual(response.status_code, 200)
        tree = html.fromstring(response.content)
        payload = {'csrf_token': tree.xpath('//input[@name="csrf_token"]/@value')[0],
            'submission_nonce': tree.xpath('//input[@name="submission_nonce"]/@value')[0],
            'customer_name': 'HTTP Customer', 'customer_phone': '+923001234567', 'customer_address': 'Mardan',
            'size_unit': 'inch', 'order_date': '2026-11-30', 'cutting_list_type_id': self.kind.id,
            'lines': json.dumps([{'length': 79.87, 'width': 19.87, 'qty': 6, 'sheet_product_id': self.sheet.id,
                                 'edge_l1': True, 'edge_l2': True, 'edge_w1': True, 'edge_w2': True,
                                 'edging_ft': 999999, 'amount_total': -100}]), 'amount_total': -99999}
        payload.update(extra)
        return payload

    def test_public_submit_replay_and_token(self):
        self.company.meb_require_captcha = True
        data = self.payload()
        response = self.url_open('/meb/booking/submit', data=data)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        booking = self.env['meb.customer.booking.form'].search([('name', '=', result['name'])])
        self.assertEqual(booking.line_ids.length_mm, 2028.698)
        self.assertEqual(booking.total_edging_ft, 99.74)
        self.assertFalse(booking.partner_id)
        self.assertFalse(booking.user_id)
        self.assertEqual(booking.source, 'portal')
        self.assertEqual(self.url_open('/meb/booking/submit', data=data).json()['name'], booking.name)
        self.assertEqual(self.url_open(result['url']).status_code, 200)
        self.assertEqual(self.url_open('/meb/booking/%s' % booking.id).status_code, 404)
        self.assertEqual(self.url_open('/meb/booking/%s?access_token=wrong' % booking.id).status_code, 404)
        view = self.url_open(result['url']).text
        self.assertNotIn('edging_rate', view)
        self.assertNotIn('Net booking amount', view)
        self.assertNotIn('internal_notes', view)

    def test_bad_payload_and_csrf(self):
        data = self.payload(customer_phone=' ')
        self.assertEqual(self.url_open('/meb/booking/submit', data=data).status_code, 400)

        data = self.payload(lines=json.dumps([{'length': 10, 'width': 10, 'qty': 1.1, 'sheet_product_id': self.sheet.id}]))
        self.assertEqual(self.url_open('/meb/booking/submit', data=data).status_code, 400)
        data = self.payload()
        del data['csrf_token']
        self.assertEqual(self.url_open('/meb/booking/submit', data=data).status_code, 400)
        data = self.payload(website_url='bot.example')
        self.assertEqual(self.url_open('/meb/booking/submit', data=data).status_code, 400)

    def test_centimetre_submission(self):
        self.sheet.sale_ok = False
        data = self.payload(size_unit='cm', lines=json.dumps([{
            'length': 101.6, 'width': 50.8, 'qty': 1, 'sheet_product_id': self.sheet.id}]))
        response = self.url_open('/meb/booking/submit', data=data)
        self.assertEqual(response.status_code, 200, response.text)
        booking = self.env['meb.customer.booking.form'].search([('name', '=', response.json()['name'])])
        self.assertEqual(booking.size_unit, 'cm')
        self.assertEqual(booking.line_ids.length_mm, 1016)
        self.assertEqual(booking.line_ids.width_mm, 508)

    def test_active_sheet_types_load_automatically_and_foreign_records_are_rejected(self):
        data = self.payload()
        self.sheet.meb_portal_published = False
        page = self.url_open('/meb/booking')
        tree = html.fromstring(page.content)
        options = json.loads(tree.xpath('//form[contains(@class, "o_meb_booking_form")]/@data-options')[0])
        self.assertIn(self.sheet.id, [sheet['id'] for sheet in options['sheets']])
        response = self.url_open('/meb/booking/submit', data=data)
        self.assertEqual(response.status_code, 200, response.text)
        self.sheet.active = False
        data = self.payload()
        self.assertEqual(self.url_open('/meb/booking/submit', data=data).status_code, 400)
        self.sheet.active = True
        other_company = self.env['res.company'].create({'name': 'Portal Forbidden Company'})
        other_type = self.env['meb.cutting.list.type'].create({'name': 'Forbidden Type', 'company_id': other_company.id})
        data = self.payload(cutting_list_type_id=other_type.id)
        self.assertEqual(self.url_open('/meb/booking/submit', data=data).status_code, 400)

    def test_carpenter_login_link_opens_the_login_form(self):
        response = self.url_open('/meb/carpenter/login')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Welcome back', response.text)
        self.assertIn('meb_carpenter_password', response.text)
        self.assertEqual(html.fromstring(response.content).xpath('//form[.//input[@id="meb_carpenter_password"]]/@action'),
                         ['/meb/carpenter/login'])

    def test_sheet_names_match_existing_types_and_save_custom_types(self):
        rows = [{'length': 40, 'width': 20, 'qty': 1, 'sheet_product_id': 0, 'sheet_name': name}
                for name in (self.sheet.name.lower(), 'Custom Oak %_', ' custom oak %_ ')]
        data = self.payload(lines=json.dumps(rows))
        response = self.url_open('/meb/booking/submit', data=data)
        self.assertEqual(response.status_code, 200, response.text)
        booking = self.env['meb.customer.booking.form'].search([('name', '=', response.json()['name'])])
        self.assertEqual(booking.line_ids[0].sheet_product_id, self.sheet)
        custom = booking.line_ids[1].sheet_product_id
        self.assertEqual(booking.line_ids[2].sheet_product_id, custom)
        self.assertEqual(custom.name, 'Custom Oak %_')
        self.assertEqual(custom.company_id, self.company)
        self.assertEqual(custom.meb_product_kind, 'sheet')
        self.assertFalse(custom.sale_ok)
        self.assertFalse(custom.purchase_ok)
        self.assertEqual(custom.list_price, 0)
        self.assertEqual((custom.meb_sheet_length_mm, custom.meb_sheet_width_mm), (2438.4, 1219.2))
        self.assertGreater(booking.sheet_service_qty, 0)
        self.assertEqual(self.url_open('/meb/booking/submit', data=data).json()['name'], booking.name)

    def test_custom_sheet_validation_and_failed_submission_leave_no_products(self):
        other_company = self.env['res.company'].create({'name': 'Foreign Sheet Company'})
        foreign = self.sheet.copy({'company_id': other_company.id})
        for values in ({'sheet_name': ' '}, {'sheet_name': 123}, {'sheet_name': 'a' * 151},
                       {'sheet_name': 'Custom', 'sheet_product_id': foreign.id}):
            row = {'length': 40, 'width': 20, 'qty': 1, 'sheet_product_id': 0, **values}
            data = self.payload(lines=json.dumps([row]))
            response = self.url_open('/meb/booking/submit', data=data)
            self.assertEqual(response.status_code, 400, response.text)
        rows = [{'length': 40, 'width': 20, 'qty': 1, 'sheet_name': 'Rolled Back Sheet'},
                {'length': 40, 'width': 20, 'qty': 0, 'sheet_name': 'Invalid'}]
        data = self.payload(lines=json.dumps(rows))
        self.assertEqual(self.url_open('/meb/booking/submit', data=data).status_code, 400)
        self.assertFalse(self.env['product.product'].search([('name', '=', 'Rolled Back Sheet')]))

    def test_carpenter_submission_keeps_custom_sheet_and_carpenter(self):
        user = new_test_user(self.env, login='sheet_carpenter', password='sheet_carpenter', groups='base.group_portal')
        user.partner_id.category_id = [Command.link(self.env.ref('meb.partner_tag_carpenter').id)]
        user.partner_id.phone = 'carpenter 555'
        self.start_tour('/meb/carpenter/booking', 'meb_carpenter_sheet_text', login=user.login, timeout=150)
        booking = self.env['meb.customer.booking.form'].search([('carpenter_id', '=', user.partner_id.id)])
        self.assertEqual(booking.source, 'carpenter_portal')
        self.assertEqual(booking.carpenter_id, user.partner_id)
        self.assertEqual(booking.customer_phone, user.partner_id.phone)
        self.assertEqual(booking.billing_partner_id, user.partner_id)
        self.assertFalse(booking.partner_id.phone)
        self.assertEqual(booking.line_ids.sheet_product_id.name, 'Carpenter Custom Sheet')

    def test_carpenter_phone_is_automatic_for_multiple_references_and_followups(self):
        user = new_test_user(self.env, login='phone_carpenter', password='phone_carpenter', groups='base.group_portal')
        user.partner_id.write({'phone': 'shared carpenter 555',
            'category_id': [Command.link(self.env.ref('meb.partner_tag_carpenter').id)]})
        unrelated = self.env['res.partner'].create({'name': 'Existing Reference', 'phone': user.partner_id.phone})
        self.authenticate(user.login, 'phone_carpenter')
        bookings = self.env['meb.customer.booking.form']
        for name in ('Kitchen Reference', 'Wardrobe Reference'):
            data = self.payload(customer_name=name, customer_phone='forged customer phone', carpenter_id=unrelated.id)
            if not bookings:
                data.pop('customer_phone')
            page = html.fromstring(self.url_open('/meb/carpenter/booking').content)
            self.assertFalse(page.xpath('//input[@name="customer_phone"]'))
            self.assertEqual(page.xpath('//label[@for="meb_name"]/text()'), ['Customer / Project Name'])
            data.update({key: page.xpath('//input[@name="%s"]/@value' % key)[0]
                         for key in ('csrf_token', 'submission_nonce')})
            response = self.url_open('/meb/carpenter/booking/submit', data=data)
            self.assertEqual(response.status_code, 200, response.text)
            booking = self.env[bookings._name].search([('name', '=', response.json()['name'])])
            self.assertEqual(booking.customer_phone, user.partner_id.phone)
            self.assertEqual(booking.carpenter_id, user.partner_id)
            self.assertEqual(booking.billing_partner_id, user.partner_id)
            self.assertEqual(booking.partner_id.name, name)
            self.assertFalse(booking.partner_id.phone)
            bookings |= booking
        first = bookings[0]
        first.action_continue_as_project()
        user.partner_id.phone = 'updated carpenter 777'
        data = self.payload(project_id=str(first.project_id.id), customer_phone='forged phone')
        response = self.url_open('/meb/carpenter/booking/submit', data=data)
        self.assertEqual(response.status_code, 200, response.text)
        followup = self.env[bookings._name].search([
            ('project_id', '=', first.project_id.id), ('id', 'not in', bookings.ids)]).ensure_one()
        self.assertEqual(followup.customer_phone, user.partner_id.phone)
        self.assertEqual(followup.partner_id, first.partner_id)
        self.assertFalse(first.partner_id.phone)
        self.assertEqual(unrelated.phone, 'shared carpenter 555')
        user.partner_id.phone = False
        response = self.url_open('/meb/carpenter/booking/submit', data=self.payload())
        self.assertEqual(response.status_code, 400)
        self.assertIn('carpenter profile', response.json()['error'])

    def _check_responsive_portal(self, size):
        self.browser_size = size
        self.touch_enabled = int(size.split('x')[0]) < 992
        user = new_test_user(self.env, login='responsive_carpenter', password='responsive_carpenter',
                             groups='base.group_portal', name='CarpenterWithALongName' * 6)
        user.partner_id.category_id = [Command.link(self.env.ref('meb.partner_tag_carpenter').id)]
        user.partner_id.phone = 'responsive carpenter 555'
        customer = self.env['res.partner'].create({'name': 'CustomerWithALongName' * 6, 'phone': 'responsive-test-phone'})
        self.env['meb.customer.booking.form'].create({
            'partner_id': customer.id, 'customer_name': customer.name, 'customer_phone': customer.phone,
            'carpenter_id': user.partner_id.id, 'bill_to': 'customer', 'source': 'carpenter_portal',
            'job_detail': 'KitchenWithALongDescription' * 5,
            'cutting_list_type_id': self.kind.id, 'edging_product_id': self.env.ref('meb.product_edging').id,
            'line_ids': [Command.create({'length_mm': 1016, 'width_mm': 508, 'sheet_product_id': self.sheet.id})],
        })
        self.start_tour('/meb/carpenter/login', 'meb_carpenter_responsive', timeout=150)

    def test_portal_small_mobile_layout(self):
        self._check_responsive_portal('320x740')

    def test_portal_mobile_layout(self):
        self._check_responsive_portal('390x844')

    def test_portal_tablet_layout(self):
        self._check_responsive_portal('768x1024')

    def test_portal_desktop_layout(self):
        self._check_responsive_portal('1366x900')

    def test_public_booking_mobile_layout(self):
        self.browser_size = '320x740'
        self.touch_enabled = True
        self.start_tour('/meb/booking', 'meb_carpenter_sheet_text', timeout=150)

    def test_mobile_cutting_field_groups(self):
        self.browser_size = '400x921'
        self.touch_enabled = True
        self.start_tour('/meb/booking', 'meb_mobile_cutting_layout', timeout=90)

    def test_private_attachments_and_bad_uploads(self):
        data = self.payload()
        bad = self.url_open('/meb/booking/submit', data=data, files={'attachments': ('fake.png', b'<script>alert(1)</script>', 'image/png')})
        self.assertEqual(bad.status_code, 400)
        stream = io.BytesIO()
        Image.new('RGB', (20,20), 'blue').save(stream, 'PNG')
        response = self.url_open('/meb/booking/submit', data=data, files={'attachments': ('sizes.png', stream.getvalue(), 'image/png')})
        self.assertEqual(response.status_code, 200, response.text)
        booking = self.env['meb.customer.booking.form'].search([('name', '=', response.json()['name'])])
        attachment = booking.attachment_ids
        self.assertFalse(attachment.public)
        path = '/meb/booking/%s/attachment/%s' % (booking.id, attachment.id)
        self.assertEqual(self.url_open(path).status_code, 404)
        secure = self.url_open(path + '?access_token=' + booking.access_token)
        self.assertEqual(secure.status_code, 200)
        self.assertEqual(secure.content, stream.getvalue())
        self.assertEqual(self.url_open('/web/content/%s' % attachment.id).status_code, 404)
        unrelated = self.env['ir.attachment'].create({'name': 'private', 'raw': b'secret', 'public': False})
        self.assertEqual(self.url_open('/meb/booking/%s/attachment/%s?access_token=%s' %
                        (booking.id, unrelated.id, booking.access_token)).status_code, 404)

    def test_rate_limit(self):
        self.env['meb.rate.limit'].search([]).unlink()
        self.company.meb_rate_limit = 1
        data = self.payload()
        self.assertEqual(self.url_open('/meb/booking/submit', data=dict(data, website_url='bot')).status_code, 400)
        self.assertEqual(self.url_open('/meb/booking/submit', data=data).status_code, 429)

    def test_free_format_phone_without_email(self):
        page = self.url_open('/meb/booking')
        tree = html.fromstring(page.content)
        self.assertFalse(tree.xpath('//input[@name="customer_email"]'))
        self.assertFalse(tree.xpath('//input[@name="customer_phone"]/@minlength'))
        data = self.payload(customer_phone='123 ext 4', customer_email='ignored@example.com')
        response = self.url_open('/meb/booking/submit', data=data)
        self.assertEqual(response.status_code, 200, response.text)
        booking = self.env['meb.customer.booking.form'].search([('name', '=', response.json()['name'])])
        self.assertEqual(booking.customer_phone, '123 ext 4')
        self.assertFalse(booking.customer_email)
