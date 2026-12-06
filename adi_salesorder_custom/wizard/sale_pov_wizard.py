from markupsafe import Markup
from odoo import _, fields, models
from odoo.exceptions import UserError

class SalePovWizard(models.TransientModel):
    _name = 'adi.sale.pov.wizard'
    _description = 'ADI POV Action or Reset'

    adi_order_id = fields.Many2one('sale.order', required=True, readonly=True)
    adi_mode = fields.Selection([('action','Add Action'),('reset','Reset POV')], required=True, readonly=True)
    adi_area = fields.Selection([('material','Material'),('capacity','Capacity'),('risk','Risk'),('commercial','Commercial'),('general','General')], default='general', string='Action area')
    adi_summary = fields.Char(string='Action summary')  # Legacy transient field; no longer used.
    adi_user_id = fields.Many2one('res.users', string='Assigned to', domain=[('active','=',True),('share','=',False)])
    adi_due_date = fields.Date(string='Due date', default=fields.Date.context_today)
    adi_reason = fields.Text(string='Details / reason', required=True)

    def action_execute(self):
        self.ensure_one()
        order = self.adi_order_id
        order._adi_check_pov_user()
        if not order.adi_pov_started or order.adi_pov_completed or order.state != 'sent':
            raise UserError(_('Initiate POV first.'))
        reason = (self.adi_reason or '').strip()
        if not reason:
            raise UserError(_('Enter details or a reset reason.'))
        if self.adi_mode == 'reset':
            order._adi_reset_pov(reason)
        else:
            user = self.adi_user_id
            area = dict(self._fields['adi_area']._description_selection(self.env)).get(self.adi_area)
            if not user or not user.active or user.share or not self.adi_due_date or not area:
                raise UserError(_('Enter an action, internal assignee and due date.'))
            order.with_user(user).check_access_rights('read')
            order.with_user(user).check_access_rule('read')
            activity = order.activity_schedule('adi_salesorder_custom.activity_type_pov', user_id=user.id, date_deadline=self.adi_due_date, summary=area, note=Markup('<p>%s</p>') % reason)
            self.env['adi.sale.pov.action'].sudo().search([('adi_activity_id','=',activity.id)]).write({'adi_area':area})
            self.env['adi.sale.workflow.wizard']._adi_send_internal(order, _('POV action required'), _('%s. Due: %s. Details: %s') % (area, self.adi_due_date.strftime('%d %b %Y'), reason), user, self.env['res.users'].browse())
        return {'type':'ir.actions.act_window_close'}
