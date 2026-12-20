import ast
import hashlib
import io
import json
import secrets
from datetime import datetime, timezone
from urllib.parse import urlencode
from PIL import Image
from pypdf import PdfReader
from werkzeug.exceptions import NotFound, RequestEntityTooLarge
from werkzeug.utils import secure_filename
from odoo import fields, http, Command, _
from odoo.exceptions import AccessDenied, AccessError, MissingError, UserError, ValidationError
from odoo.http import request
from odoo.http.session import authenticate, logout, save_session
from odoo.http.stream import content_disposition
from odoo.tools.mimetypes import guess_mimetype
from odoo.addons.portal.controllers.portal import CustomerPortal
from ..models.meb_calc import parse_length, to_mm


class BookingPortal(CustomerPortal):
    def _company(self):
        return request.env.website.sudo().company_id

    def _options(self, company):
        products = request.env['product.product'].sudo().search([
            ('meb_product_kind', '=', 'sheet'), ('active', '=', True),
            ('company_id', 'in', [False, company.id])])
        types = request.env['meb.cutting.list.type'].sudo().search([('company_id', '=', company.id), ('active', '=', True)])
        sheet_defaults = ast.literal_eval(request.env.ref('meb.action_sheets').sudo().context)
        return {'sheets': [{'id': p.id, 'name': p.display_name,
                            'length': p.meb_sheet_length_mm, 'width': p.meb_sheet_width_mm,
                            'allowRotation': p.meb_allow_rotation} for p in products],
                'types': [{'id': t.id, 'name': t.name} for t in types],
                'sheetDefaults': {'length': sheet_defaults['default_meb_sheet_length_mm'],
                                  'width': sheet_defaults['default_meb_sheet_width_mm'], 'allowRotation': True},
                'maxLines': company.meb_portal_max_lines, 'maxPanel': company.meb_max_panel_mm,
                'maxUpload': company.meb_portal_max_upload_mb, 'allowance': company.meb_edging_allowance_mm,
                'kerfMm': 5,
                'mmPrecision': company.meb_mm_precision, 'inchPrecision': company.meb_inch_precision}

    @http.route('/meb/booking', type='http', auth='public', website=True, methods=['GET'], sitemap=True)
    def booking_form(self, **kw):
        if not self._company().meb_public_booking:
            raise NotFound()
        return self._render_booking_form('/meb/booking/submit')

    def _render_booking_form(self, action, project=None, carpenter_portal=False, carpenter=None):
        company = self._company()
        nonce = secrets.token_urlsafe(32)
        request.session['meb_nonces'] = (request.session.get('meb_nonces', []) + [nonce])[-5:]
        options = self._options(company)
        initial = {}
        if project:
            initial = project._booking_defaults()
            last = project.booking_ids.filtered(lambda booking: booking.state != 'cancel').sorted(
                lambda booking: (booking.order_date, booking.id))[-1:]
            initial['size_unit'] = last.size_unit or 'inch'
            initial['customer_address'] = initial['customer_address'] or (last.customer_address if last else '')
        response = request.render('meb.booking_form_page', {'options_json': json.dumps(options), 'options': options,
            'nonce': nonce, 'today': fields.Date.context_today(request.env.user), 'company': company,
            'submit_action': action, 'project': project, 'initial': initial, 'carpenter': carpenter,
            'carpenter_portal': carpenter_portal})
        return self._private(response)

    @http.route('/meb/carpenter/login', type='http', auth='public', website=True, methods=['GET', 'POST'], csrf=True, sitemap=False)
    def carpenter_login(self, **kw):
        error = ''
        login = ''
        if request.httprequest.method == 'POST':
            login = (kw.get('login') or '').strip()
            try:
                authenticate(request.session, request.env, {
                    'login': login, 'password': kw.get('password') or '', 'type': 'password'})
                if not request.session.uid or request.env.user._is_public() or not request.env.user.share:
                    raise AccessDenied()
                self._carpenter()
                save_session(request, request.env)
                return request.redirect('/meb/carpenter')
            except (AccessDenied, NotFound):
                logout(request.session, keep_db=True)
                request.update_env(user=request.env.website.sudo().user_id.id)
                # Rotate before rendering the retry form's CSRF token.
                save_session(request)
                error = _('Incorrect username or password, or this account is not set up as a carpenter.')
        elif not request.env.user._is_public():
            try:
                self._carpenter()
                return request.redirect('/meb/carpenter')
            except NotFound:
                pass
        return self._private(request.render('meb.carpenter_login_page', {'error': error, 'login': login}))

    def _carpenter(self):
        if request.env.user._is_public() or not request.env.user.share:
            raise NotFound()
        partner = request.env.user.partner_id
        tag = request.env.ref('meb.partner_tag_carpenter')
        if not partner or tag not in partner.category_id:
            raise NotFound()
        return partner

    @http.route('/meb/carpenter', type='http', auth='user', website=True, methods=['GET'], sitemap=False)
    def carpenter_dashboard(self, **kw):
        carpenter = self._carpenter()
        company = self._company()
        search_term = (kw.get('q') or '').strip()[:150]
        try:
            page = min(200, max(0, int(kw.get('page', 0))))
        except (TypeError, ValueError):
            page = 0
        status_filter = kw.get('status') if kw.get('status') in ('all', 'pending', 'in_progress', 'completed', 'cancelled') else 'in_progress'
        domain = [('carpenter_id', '=', carpenter.id), ('company_id', '=', company.id), ('is_job', '=', False)]
        if search_term:
            domain += ['|', ('customer_name', 'ilike', search_term), ('partner_id.name', 'ilike', search_term)]
        Booking = request.env['meb.customer.booking.form'].sudo()
        bookings = Booking.search(domain, order='order_date desc, id desc', limit=51, offset=page * 50)
        has_next = len(bookings) > 50
        bookings = bookings[:50]
        project_ids = bookings.project_id.ids
        project_jobs = Booking.search([
            ('project_id', 'in', project_ids), ('carpenter_id', '=', carpenter.id),
            ('company_id', '=', company.id)], order='id') if project_ids else Booking
        jobs_by_project = {}
        for job in project_jobs:
            jobs_by_project.setdefault(job.project_id.id, []).append(job)
        status = {'draft': _('Awaiting Review'), 'confirmed': _('Confirmed'), 'ordered': _('In Production'),
                  'invoiced': _('Invoiced'), 'done': _('Completed'), 'cancel': _('Cancelled')}
        project_status = {'open': _('Open'), 'progress': _('In Progress'), 'work_done': _('Work Completed'), 'closed': _('Closed')}
        orders = []
        for booking in bookings:
            jobs = jobs_by_project.get(booking.project_id.id, []) if booking.project_id else [booking]
            order_status = project_status.get(booking.project_id.state) if booking.project_id else status.get(booking.state, booking.state)
            if booking.project_id:
                filter_status = {'open': 'pending', 'progress': 'in_progress',
                                 'work_done': 'completed', 'closed': 'completed'}.get(booking.project_id.state, 'pending')
                if jobs and all(job.state == 'cancel' for job in jobs):
                    filter_status = 'cancelled'
            else:
                filter_status = ('cancelled' if booking.state == 'cancel' else 'pending' if booking.state == 'draft'
                                 else 'completed' if booking.work_done or booking.state == 'done' else 'in_progress')
            orders.append({
                'id': booking.id, 'name': booking.project_id.name if booking.project_id else booking.name,
                'title': booking.project_id.title if booking.project_id else (booking.job_detail or booking.cutting_list_type_id.name),
                'customer': booking.customer_name, 'date': fields.Date.to_string(booking.order_date),
                'status': order_status, 'filter_status': filter_status,
                'continue_url': f'/meb/carpenter/booking?project_id={booking.project_id.id}'
                    if booking.project_id and not booking.project_id.is_closed else '',
                'jobs': [{
                    'id': job.id, 'name': _('Job %(number)s', number=job.job_number if job.project_id else 1),
                    'detail': job.job_detail or job.cutting_list_type_id.name,
                    'status': _('Work Completed') if job.work_done else status.get(job.state, job.state),
                    'pieces': job.total_panels, 'url': f'/meb/carpenter/order/{job.id}',
                } for job in jobs],
            })
        return self._private(request.render('meb.carpenter_dashboard', {
            'carpenter': carpenter, 'orders': orders, 'search_term': search_term,
            'status_filter': status_filter,
            'has_prev': page > 0, 'has_next': has_next,
            'previous_url': '/meb/carpenter?' + urlencode({'q': search_term, 'status': status_filter, 'page': page - 1}),
            'next_url': '/meb/carpenter?' + urlencode({'q': search_term, 'status': status_filter, 'page': page + 1}),
        }))

    @http.route('/meb/carpenter/order/<int:booking_id>', type='http', auth='user', website=True, methods=['GET'], sitemap=False)
    def carpenter_order(self, booking_id, **kw):
        carpenter = self._carpenter()
        booking = request.env['meb.customer.booking.form'].sudo().browse(booking_id).exists()
        if not booking or booking.carpenter_id != carpenter or booking.company_id != self._company():
            raise NotFound()
        return self._private(request.render('meb.booking_view', {'booking': booking, 'token': booking._portal_ensure_token()}))

    @http.route('/meb/carpenter/logout', type='http', auth='user', website=True, methods=['POST'], csrf=True, sitemap=False)
    def carpenter_logout(self, **kw):
        logout(request.session, keep_db=True)
        return request.redirect('/meb/carpenter/login')

    @http.route('/meb/carpenter/booking', type='http', auth='user', website=True, methods=['GET'])
    def carpenter_booking_form(self, **kw):
        carpenter = self._carpenter()
        project = False
        if kw.get('project_id'):
            try:
                project_id = int(kw['project_id'])
            except (TypeError, ValueError):
                raise NotFound() from None
            project = request.env['meb.project'].sudo().search([
                ('id', '=', project_id), ('carpenter_id', '=', carpenter.id),
                ('company_id', '=', self._company().id), ('is_closed', '=', False)], limit=1)
            if not project:
                raise NotFound()
        return self._render_booking_form('/meb/carpenter/booking/submit', project, carpenter_portal=True, carpenter=carpenter)

    @http.route('/meb/booking/options', type='jsonrpc', auth='public', website=True)
    def booking_options(self):
        company = self._company()
        if not company.meb_public_booking:
            raise NotFound()
        return self._options(company)

    def _rate_limit(self, company):
        # Atomic database upsert serializes concurrent requests across all workers.
        key = hashlib.sha256(('%s:%s:%s' % (company.id, request.httprequest.remote_addr,
            datetime.now(timezone.utc).strftime('%Y%m%d%H'))).encode()).hexdigest()
        request.env.cr.execute('''INSERT INTO meb_rate_limit (key, company_id, count, create_date, write_date)
            VALUES (%s, %s, 1, NOW(), NOW()) ON CONFLICT (key)
            DO UPDATE SET count = meb_rate_limit.count + 1, write_date = NOW() RETURNING count''', [key, company.id])
        return request.env.cr.fetchone()[0] <= company.meb_rate_limit

    def _uploads(self, company):
        files = [f for f in request.httprequest.files.getlist('attachments') if f.filename]
        if len(files) > 5:
            raise ValidationError(_('Upload at most five files.'))
        result, total = [], 0
        limit = company.meb_portal_max_upload_mb * 1024 * 1024
        for upload in files:
            data = upload.read(limit + 1)
            total += len(data)
            if len(data) > limit or total > limit * 3:
                raise ValidationError(_('Attachments exceed the upload limit.'))
            mime = guess_mimetype(data)
            if mime not in ('image/jpeg', 'image/png', 'image/webp', 'application/pdf'):
                raise ValidationError(_('Only JPEG, PNG, WebP and PDF files are accepted.'))
            try:
                if mime.startswith('image/'):
                    with Image.open(io.BytesIO(data)) as image:
                        if image.width * image.height > 40_000_000:
                            raise ValueError('Image too large')
                        image.verify()
                else:
                    pdf = PdfReader(io.BytesIO(data), strict=True)
                    root = pdf.trailer['/Root']
                    if pdf.is_encrypted or not len(pdf.pages) or len(pdf.pages) > 100 or any(k in root for k in ('/OpenAction', '/AA', '/Names', '/AcroForm')):
                        raise ValueError('Unsupported PDF')
            except Exception as exc:
                raise ValidationError(_('The attachment is corrupt, encrypted or contains unsupported active content.')) from exc
            result.append((secure_filename(upload.filename)[:150] or 'cutting-list', mime, data))
        return result

    def _payload(self, post, company, carpenter=None):
        def text(key, maximum, required=False):
            value = post.get(key, '')
            if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
                raise ValidationError(_('Invalid value for %s.', key))
            return value.strip()
        unit = text('size_unit', 5, True)
        if unit not in ('inch', 'cm', 'mm'):
            raise ValidationError(_('Choose inches, centimetres or millimetres.'))
        phone = (carpenter.phone or '').strip() if carpenter else text('customer_phone', 40, True)
        if carpenter and (not phone or len(phone) > 40):
            raise ValidationError(_('Ask the workshop to set a phone number of up to 40 characters on your carpenter profile.'))
        try:
            type_id = int(post.get('cutting_list_type_id', '0'))
            order_date = fields.Date.to_date(post.get('order_date'))
            lines = json.loads(post.get('lines', '[]'))
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise ValidationError(_('Invalid cutting list, date or rows.')) from exc
        if not order_date:
            raise ValidationError(_('Order date is required.'))
        types = request.env['meb.cutting.list.type'].sudo().search([('id', '=', type_id), ('company_id', '=', company.id), ('active', '=', True)])
        if not types or not isinstance(lines, list) or not 1 <= len(lines) <= company.meb_portal_max_lines:
            raise ValidationError(_('Choose an active cutting list type and add a valid number of rows.'))
        products = request.env['product.product'].sudo().search([('meb_product_kind', '=', 'sheet'),
            ('active', '=', True), ('company_id', 'in', [False, company.id])])
        allowed = set(products.ids)
        commands = []
        for index, line in enumerate(lines, 1):
            try:
                if not isinstance(line, dict) or type(line.get('qty')) is not int or not 1 <= line['qty'] <= 9999:
                    raise ValueError('Quantity must be a whole number between 1 and 9999.')
                sheet_id = line.get('sheet_product_id', 0)
                if type(sheet_id) is not int or (sheet_id and sheet_id not in allowed):
                    raise ValueError('Choose an active sheet type.')
                sheet_name = line.get('sheet_name')
                if sheet_name is not None:
                    if not isinstance(sheet_name, str) or not sheet_name.strip() or len(sheet_name) > 150:
                        raise ValueError('Enter a sheet type of up to 150 characters.')
                    sheet_name = sheet_name.strip()
                elif not sheet_id:
                    raise ValueError('Enter a sheet type.')
                edges = {k: line.get(k, True) for k in ('edge_l1', 'edge_l2', 'edge_w1', 'edge_w2')}
                if any(type(v) is not bool for v in edges.values()):
                    raise ValueError('Edges must be Boolean selections.')
                length, width = to_mm(line.get('length'), unit), to_mm(line.get('width'), unit)
                if not 0 < length <= company.meb_max_panel_mm or not 0 < width <= company.meb_max_panel_mm:
                    raise ValueError('Dimensions exceed the allowed range.')
                label = line.get('panel_name', '')
                if not isinstance(label, str) or len(label) > 120:
                    raise ValueError('Panel label is too long.')
                if sheet_name is not None:
                    sheet = products.filtered(lambda p: p.display_name.strip().casefold() == sheet_name.casefold()
                                              or p.name.strip().casefold() == sheet_name.casefold())[:1]
                    if not sheet:
                        defaults = ast.literal_eval(request.env.ref('meb.action_sheets').sudo().context)
                        sheet = products.with_company(company).with_context(**defaults).create({
                            'name': sheet_name, 'company_id': company.id})
                        products |= sheet
                        allowed.add(sheet.id)
                    sheet_id = sheet.id
                commands.append(Command.create({'sequence': index * 10, 'panel_name': label, 'length_mm': length,
                    'width_mm': width, 'length': float(parse_length(line['length'])), 'width': float(parse_length(line['width'])),
                    'qty': line['qty'], 'sheet_product_id': sheet_id, **edges}))
            except (ValueError, TypeError, ArithmeticError) as exc:
                raise ValidationError(_('Row %(row)s: %(error)s', row=index, error=str(exc))) from exc
        edging = company.meb_default_edging_product_id
        if not edging or not edging.active or edging.meb_product_kind != 'edging' or edging.company_id not in (company, request.env['res.company']):
            raise ValidationError(_('Online booking is awaiting company configuration. Please contact the workshop.'))
        return {'customer_name': text('customer_name', 150, True), 'customer_phone': phone,
            'customer_address': text('customer_address', 500),
            'size_unit': unit, 'cutting_list_type_id': type_id, 'order_date': order_date,
            'note': text('note', 5000), 'line_ids': commands, 'company_id': company.id,
            'edging_product_id': edging.id, 'source': 'portal', 'user_id': False, 'partner_id': False,
            'bill_to': 'carpenter' if carpenter else 'customer'}

    @http.route('/meb/booking/submit', type='http', auth='public', website=True, methods=['POST'], csrf=True)
    def submit_booking(self, **post):
        return self._submit_booking(post, 'portal')

    @http.route('/meb/carpenter/booking/submit', type='http', auth='user', website=True, methods=['POST'], csrf=True)
    def submit_carpenter_booking(self, **post):
        return self._submit_booking(post, 'carpenter_portal', self._carpenter())

    def _submit_booking(self, post, source, carpenter=None):
        company = self._company()
        if source == 'portal' and not company.meb_public_booking:
            raise NotFound()
        if not self._rate_limit(company):
            return self._json({'error': _('Too many attempts. Please try again in an hour.')}, 429)
        nonce = post.get('submission_nonce', '')
        valid_nonce = isinstance(nonce, str) and any(secrets.compare_digest(nonce, n) for n in request.session.get('meb_nonces', []))
        if post.get('website_url') or not nonce or not valid_nonce:
            return self._json({'error': _('This form has expired. Reload the booking page.')}, 400)
        submission_key = hashlib.sha256(('%s:%s' % (company.id, nonce)).encode()).hexdigest()
        # This also serializes replays before the unique submission constraint is reached.
        request.env.cr.execute('SELECT pg_advisory_xact_lock(%s)', [int(submission_key[:15], 16)])
        existing = request.env['meb.customer.booking.form'].sudo().search([('submission_key', '=', submission_key)], limit=1)
        if existing:
            return self._json({'name': existing.display_name, 'url': existing.get_portal_url()})
        try:
            with request.env.cr.savepoint():
                values = self._payload(post, company, carpenter)
                values['source'] = source
                if carpenter:
                    values['carpenter_id'] = carpenter.id
                    if not values['customer_address']:
                        raise ValidationError(_('Enter the customer address.'))
                    project_id = (post.get('project_id') or '').strip()
                    if project_id:
                        try:
                            project_id = int(project_id)
                        except (TypeError, ValueError) as exc:
                            raise ValidationError(_('Choose one of your open orders.')) from exc
                        project = request.env['meb.project'].sudo().search([
                            ('id', '=', project_id), ('carpenter_id', '=', carpenter.id),
                            ('company_id', '=', company.id), ('is_closed', '=', False)], limit=1)
                        if not project:
                            raise ValidationError(_('This order is closed or does not belong to your carpenter account.'))
                        job_type, unit = values['cutting_list_type_id'], values['size_unit']
                        defaults = project._booking_defaults()
                        last = project.booking_ids.filtered(lambda booking: booking.state != 'cancel').sorted(
                            lambda booking: (booking.order_date, booking.id))[-1:]
                        defaults['customer_phone'] = values['customer_phone']
                        defaults['customer_address'] = defaults['customer_address'] or (last.customer_address if last else '')
                        values.update(defaults)
                        values.update({'project_id': project.id, 'carpenter_id': carpenter.id,
                            'cutting_list_type_id': job_type, 'size_unit': unit,
                            'order_date': values['order_date'], 'note': values['note'],
                            'line_ids': values['line_ids'], 'source': source, 'user_id': False,
                            'submission_key': submission_key})
                elif post.get('project_id'):
                    raise ValidationError(_('Only a carpenter can continue an existing order.'))
                uploads = self._uploads(company)
                values['submission_key'] = submission_key
                booking = request.env['meb.customer.booking.form'].sudo().with_company(company).create(values)
                for filename, mime, data in uploads:
                    attachment = request.env['ir.attachment'].sudo().create({'name': filename, 'mimetype': mime,
                        'raw': data, 'res_model': booking._name, 'res_id': booking.id, 'public': False})
                    booking.attachment_ids = [Command.link(attachment.id)]
                booking.message_post(body=_('New carpenter website submission. Review the measurements, attachments, customer and pricing.')) if carpenter else booking.message_post(body=_('New public booking submitted. Review customer matching and pricing.'))
                if company.meb_review_user_id:
                    booking.activity_schedule('mail.mail_activity_data_todo', user_id=company.meb_review_user_id.id,
                        summary=_('Review new booking'))
                return self._json({'name': booking.display_name, 'url': booking.get_portal_url()})
        except (ValidationError, UserError, ValueError, TypeError) as exc:
            return self._json({'error': str(exc)}, 400)

    @staticmethod
    def _private(response):
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        return response

    def _json(self, value, status=200):
        return self._private(request.make_json_response(value, status=status))

    def _booking(self, booking_id, access_token):
        try:
            booking = self._document_check_access('meb.customer.booking.form', booking_id, access_token)
            if booking.company_id != self._company():
                raise NotFound()
            return booking
        except (AccessError, MissingError):
            raise NotFound() from None

    @http.route('/meb/booking/<int:booking_id>', type='http', auth='public', website=True, methods=['GET'])
    def view_booking(self, booking_id, access_token=None, **kw):
        booking = self._booking(booking_id, access_token)
        return self._private(request.render('meb.booking_view', {'booking': booking, 'token': access_token or ''}))

    @http.route('/meb/booking/<int:booking_id>/pdf', type='http', auth='public', website=True, methods=['GET'])
    def print_booking(self, booking_id, access_token=None, **kw):
        booking = self._booking(booking_id, access_token)
        pdf, _format = request.env['ir.actions.report'].sudo()._render_qweb_pdf(
            'meb.report_cutlist', res_ids=booking.ids, data={'public_booking': True})
        return self._private(request.make_response(pdf, headers=[('Content-Type', 'application/pdf'),
            ('Content-Disposition', content_disposition(booking.name.replace('/', '-') + '.pdf'))]))

    @http.route('/meb/booking/<int:booking_id>/attachment/<int:attachment_id>', type='http', auth='public', website=True, methods=['GET'])
    def download_attachment(self, booking_id, attachment_id, access_token=None, **kw):
        booking = self._booking(booking_id, access_token)
        attachment = booking.attachment_ids.filtered(lambda a: a.id == attachment_id)
        if not attachment:
            raise NotFound()
        return self._private(request.make_response(bytes(attachment.raw), headers=[
            ('Content-Type', attachment.mimetype), ('Content-Disposition', content_disposition(attachment.name))]))

    @http.route('/meb/booking/<int:booking_id>/export', type='http', auth='user', methods=['GET'])
    def export_csv(self, booking_id, **kw):
        if not request.env.user.has_group('meb.group_meb_user'):
            raise NotFound()
        booking = request.env['meb.customer.booking.form'].browse(booking_id).exists()
        if not booking:
            raise NotFound()
        booking.check_access('read')
        return self._private(request.make_response(booking._csv_data(), headers=[('Content-Type', 'text/csv; charset=utf-8'),
            ('Content-Disposition', content_disposition(booking.name.replace('/', '-') + '.csv'))]))
