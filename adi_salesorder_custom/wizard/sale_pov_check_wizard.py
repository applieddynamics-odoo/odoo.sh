from odoo import _, fields, models
from odoo.exceptions import UserError


class SalePovCheckWizard(models.TransientModel):
    _name = 'adi.sale.pov.check.wizard'
    _description = 'Purchase Order Verification Checklist'

    adi_order_id = fields.Many2one('sale.order', required=True, readonly=True)
    adi_pov_material = fields.Boolean(string='Material price and availability verified')
    adi_pov_capacity = fields.Boolean(string='Departmental load and capacity assessed')
    adi_pov_risk = fields.Boolean(string='Risk assessment is current')
    adi_pov_commercial = fields.Boolean(string='Commercial terms verified')

    adi_pov_review_notes = fields.Text(string="Review notes")
    adi_actions = fields.Text(related="adi_order_id.adi_pov_live_summary", readonly=True)

    def _save_checks(self):
        self.ensure_one()
        self.adi_order_id._adi_save_pov_checks({name: self[name] for name in ('adi_pov_material', 'adi_pov_capacity', 'adi_pov_risk', 'adi_pov_commercial', 'adi_pov_review_notes')})
        return self.adi_order_id

    def action_save(self):
        self._save_checks()
        return {'type': 'ir.actions.act_window_close'}

    def action_add(self):
        return self._save_checks().action_adi_pov_action()

    def action_proceed(self):
        return self._save_checks().action_adi_complete_pov()

    def action_request_executive(self):
        order = self._save_checks()
        order._adi_check_pov()
        order._adi_check_gate()
        approval = order.adi_pov_approval_ids
        if not approval._adi_requires_executive() or approval.adi_status != 'to_review':
            raise UserError(_('Executive approval is not required or is already recorded.'))
        users = self.env['adi.sale.approval.type'].sudo().search([('adi_code', 'in', ['ceo', 'coo'])]).mapped('adi_authorised_user_ids').filtered(lambda u: u.active and not u.share and u.partner_id.email)
        if not users:
            raise UserError(_('Configure an executive with an email address first.'))
        self.env['adi.sale.workflow.wizard']._adi_send_internal(order, _('Executive approval required'), _('POV checks are complete. Please review and record Final Commercial Approval.'), users, self.env['res.users'].browse())
        return {'type': 'ir.actions.act_window_close'}
