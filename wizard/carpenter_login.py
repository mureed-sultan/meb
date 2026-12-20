from odoo import fields, models, _, Command
from odoo.exceptions import AccessError, UserError, ValidationError


class CarpenterLogin(models.TransientModel):
    _name = 'meb.carpenter.login'
    _description = 'Manage Carpenter Website Login'
    _transient_max_hours = 0.2

    partner_id = fields.Many2one('res.partner', required=True, readonly=True)
    login = fields.Char(required=True, string='Username')
    password = fields.Char(string='New Password', copy=False)
    confirm_password = fields.Char(string='Confirm Password', copy=False)

    def action_save(self):
        self.ensure_one()
        if not self.env.user.has_group('meb.group_meb_manager'):
            raise AccessError(_('Only an MEB manager can manage carpenter logins.'))
        partner = self.partner_id
        carpenter_tag = self.env.ref('meb.partner_tag_carpenter')
        if not partner.meb_is_carpenter:
            raise UserError(_('Choose a carpenter contact.'))
        if carpenter_tag not in partner.category_id:
            partner.write({'category_id': [Command.link(carpenter_tag.id)]})
        password = (self.password or '').strip()
        if (password != (self.confirm_password or '').strip() or len(password) < 7
                or not any(char.isalpha() for char in password) or not any(char.isdigit() for char in password)):
            raise ValidationError(_('Passwords must match, contain at least 7 characters, and include a letter and a number.'))
        login = self.login.strip()
        if not login:
            raise ValidationError(_('Enter a username.'))
        users = partner.user_ids
        if len(users) > 1 or (users and not users.share):
            raise UserError(_('This contact already has a non-portal or multiple user accounts.'))
        if users:
            user = users.sudo()
            user.write({'login': login, 'active': True})
        else:
            user = self.env['res.users'].sudo().with_context(no_reset_password=True).create({
                'name': partner.name, 'login': login, 'partner_id': partner.id,
                'company_id': self.env.company.id, 'company_ids': [Command.set([self.env.company.id])],
                'group_ids': [Command.set([self.env.ref('base.group_portal').id])],
            })
        user._change_password(password)
        self.write({'password': False, 'confirm_password': False})
        return {'type': 'ir.actions.act_window_close'}
