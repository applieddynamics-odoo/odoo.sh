from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SaleFinalApprovalWizard(models.TransientModel):
    _name = 'adi.sale.final.approval.wizard'
    _description = 'ADI Final Commercial Approval Acknowledgement'

    adi_approval_id = fields.Many2one('adi.sale.approval', required=True, readonly=True)
    adi_actions = fields.Text(compute='_compute_actions')
    adi_ack = fields.Boolean(string='I acknowledge the outstanding delivery actions')

    @api.depends('adi_approval_id')
    def _compute_actions(self):
        for wizard in self:
            order = wizard.adi_approval_id.adi_sale_order_id
            wizard.adi_actions = '\n'.join('%s - %s - %s' % (a.summary or '', a.user_id.name, a.date_deadline.strftime('%d %b %Y')) for a in order._adi_pov_actions()) if order else ''

    def action_approve(self):
        self.ensure_one()
        approval = self.adi_approval_id
        if approval.adi_gate != 'pov' or approval.adi_status != 'to_review':
            raise UserError(_('Select an outstanding Final Commercial Approval.'))
        if approval.adi_sale_order_id._adi_pov_actions() and not self.adi_ack:
            raise UserError(_('Acknowledge the outstanding delivery actions.'))
        approval.write({'adi_status': 'approved'})
        return {'type': 'ir.actions.act_window_close'}
