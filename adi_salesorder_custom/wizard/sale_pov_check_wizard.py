from odoo import _, api, fields, models
from odoo.exceptions import UserError, AccessError


class SalePovCheckWizard(models.TransientModel):
    _name = 'adi.sale.pov.check.wizard'
    _description = 'Purchase Order Verification Checklist'

    adi_order_id = fields.Many2one('sale.order', required=True, readonly=True)
    adi_pov_material = fields.Boolean(string='Material price and availability verified')
    adi_pov_capacity = fields.Boolean(string='Departmental load and capacity assessed')
    adi_pov_risk = fields.Boolean(string='Risk assessment is current')
    adi_pov_commercial = fields.Boolean(string='Commercial terms verified')

    adi_customer_po_date = fields.Date(string='Customer PO Date')
    adi_customer_po_received_date = fields.Date(string='Customer PO Received Date')
    adi_pov_review_notes = fields.Text(string="Review notes")
    adi_actions = fields.Text(related="adi_order_id.adi_pov_live_summary", readonly=True)

    adi_verified = fields.Boolean(related='adi_order_id.adi_pov_completed')
    adi_escalation_reason = fields.Text(string='Reason for executive approval')
    adi_comments = fields.Text(string='Approval comments')
    adi_ack = fields.Boolean(string='I acknowledge the outstanding delivery actions')
    adi_has_actions = fields.Boolean(compute='_compute_authority')
    adi_can_approve = fields.Boolean(compute='_compute_authority')
    adi_financial_summary = fields.Char(string='Contract Value', compute='_compute_authority')
    adi_financial_escalation = fields.Boolean(compute='_compute_authority')

    @api.depends('adi_order_id')
    def _compute_authority(self):
        for wizard in self:
            order = wizard.adi_order_id
            approval = order.adi_pov_approval_ids
            wizard.adi_has_actions = bool(order and order._adi_pov_actions())
            wizard.adi_can_approve = False
            wizard.adi_financial_escalation = False
            wizard.adi_financial_summary = False
            if len(approval) == 1:
                wizard.adi_financial_escalation = approval._adi_requires_executive()
                wizard.adi_financial_summary = '%s %s / limit %s - %s' % (order.currency_id.name, format(order.amount_untaxed, ',.2f'), format(approval._adi_limit(), ',.2f'), _('Executive approval required') if approval._adi_requires_executive() or order.adi_pov_escalation_reason else _('Departmental approval permitted'))
                try:
                    approval._get_approval_authority()
                    wizard.adi_can_approve = True
                except (UserError, AccessError):
                    pass

    def _save_checks(self):
        self.ensure_one()
        if self.adi_order_id.adi_pov_completed:
            return self.adi_order_id
        self.adi_order_id._adi_save_pov_checks({name: self[name] for name in ('adi_pov_material', 'adi_pov_capacity', 'adi_pov_risk', 'adi_pov_commercial', 'adi_pov_review_notes', 'adi_customer_po_date', 'adi_customer_po_received_date')})
        return self.adi_order_id

    def action_save(self):
        self._save_checks()
        return {'type': 'ir.actions.act_window_close'}

    def action_add(self):
        return self._save_checks().action_adi_pov_action()

    def action_proceed(self):
        order = self._save_checks()
        if order._adi_pov_actions() and not self.adi_ack:
            raise UserError(_('Acknowledge the outstanding delivery actions.'))
        order.adi_pov_approval_ids._adi_write_decision({'adi_status':'approved','adi_comments':self.adi_comments}, final_wizard=True)
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_request_executive(self):
        self.ensure_one()
        order = self.adi_order_id
        order._adi_check_pov_user()
        order._adi_check_gate()
        if order.state != 'sent' or order.adi_final_signed:
            raise UserError(_('Executive approval is not required or is already recorded.'))
        if not all(self[name] for name in ('adi_pov_material', 'adi_pov_capacity', 'adi_pov_risk', 'adi_pov_commercial')):
            raise UserError(_('Complete all four POV checks.'))
        self.adi_escalation_reason = False
        return self._adi_dialog('view_sale_pov_escalation_form', _('Request Executive Approval'))

    def _adi_dialog(self, view, title):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': title,
                'res_model': self._name, 'res_id': self.id,
                'views': [(self.env.ref('adi_salesorder_custom.' + view).id, 'form')],
                'target': 'new'}

    def action_back_to_pov(self):
        return self._adi_dialog('view_sale_pov_check_wizard_form', _('Purchase Order Verification'))

    def action_submit_executive(self):
        order = self._save_checks()
        order._adi_check_pov()
        order._adi_check_gate()
        approval = order.adi_pov_approval_ids
        if approval.adi_status != 'to_review':
            raise UserError(_('Executive approval is not required or is already recorded.'))
        reason = (self.adi_escalation_reason or '').strip()
        if not reason and not approval._adi_requires_executive():
            raise UserError(_('Enter the reason for discretionary executive approval.'))
        if approval._adi_requires_executive():
            if not approval._adi_limit():
                financial_reason = _('No departmental approval limit configured for %s.') % order.currency_id.name
            else:
                financial_reason = _('Contract value %s %s meets or exceeds the departmental approval limit of %s.') % (order.currency_id.name, format(order.amount_untaxed, ',.2f'), format(approval._adi_limit(), ',.2f'))
            reason = financial_reason + ('\n' + reason if reason else '')
        order._adi_escalate_pov(reason, 'financial' if approval._adi_requires_executive() else 'discretionary')
        users = self.env['adi.sale.approval.type'].sudo().search([('adi_code', 'in', ['ceo', 'coo'])]).mapped('adi_authorised_user_ids').filtered(lambda u: u.active and not u.share and u.partner_id.email)
        if not users:
            raise UserError(_('Configure an executive with an email address first.'))
        self.env['adi.sale.workflow.wizard']._adi_send_internal(order, _('Executive approval required'), _('POV checks are complete. Please review and approve. Reason: %s') % reason, users, self.env['res.users'].browse())
        return {'type': 'ir.actions.act_window_close'}
