from markupsafe import Markup
from odoo import _, api, fields, models, tools
from odoo.exceptions import UserError


class SaleWorkflowWizard(models.TransientModel):
    _name = 'adi.sale.workflow.wizard'
    _description = 'ADI Sales Workflow Wizard'

    adi_order_id = fields.Many2one('sale.order', required=True, readonly=True, ondelete='cascade')
    adi_event = fields.Selection([('request', 'Send for Approval'), ('sent', 'Mark Quotation as Sent'),
                                  ('confirm', 'Confirm Sales Order')], required=True, readonly=True)
    adi_to_ids = fields.Many2many('res.users', 'adi_workflow_to_rel', 'wizard_id', 'user_id',
                                 string='To - Action required', domain=[('active', '=', True), ('share', '=', False)])
    adi_cc_ids = fields.Many2many('res.users', 'adi_workflow_cc_rel', 'wizard_id', 'user_id',
                                 string='CC - For information', domain=[('active', '=', True), ('share', '=', False)])
    adi_message = fields.Text(string='Additional instructions')

    @api.model
    def _adi_defaults(self, order, event):
        types = self.env['adi.sale.approval.type'].sudo().search([])
        def users(codes):
            return types.filtered(lambda t: t.adi_code in codes).mapped('adi_authorised_user_ids')
        to = self.env['res.users'].sudo().browse()
        cc = users(['ceo', 'coo', 'finance'])
        if event == 'request':
            to = users(['systems', 'software', 'commercial', 'final_commercial'])
        elif event == 'confirm':
            to = users(['finance'])
            cc = users(['ceo', 'coo']) | (order.adi_proposal_approval_ids | order.adi_pov_approval_ids).sudo().mapped('adi_approved_by_id')
        to = to.filtered(lambda u: u.active and not u.share and (event == 'confirm' or u.id != self.env.uid))
        cc = (cc - to).filtered(lambda u: u.active and not u.share and u.id != self.env.uid)
        return {'adi_order_id': order.id, 'adi_event': event,
                'adi_to_ids': [(6, 0, to.ids)], 'adi_cc_ids': [(6, 0, cc.ids)]}

    def _adi_subject(self):
        self.ensure_one()
        labels = {'request': 'Proposal Approval Required', 'sent': 'Proposal Released', 'confirm': 'Sales Order Confirmed'}
        return '%s - %s' % (self.adi_order_id.name, labels[self.adi_event])

    def action_execute(self):
        self.ensure_one()
        order = self.adi_order_id
        event = self.adi_event
        order._adi_check_workflow(event)
        to = self.adi_to_ids.sudo()
        cc = self.adi_cc_ids.sudo() - to
        if event == 'confirm':
            finance = self.env['adi.sale.approval.type'].sudo().search([('adi_code', '=', 'finance')]).adi_authorised_user_ids
            if not finance or not finance <= to:
                raise UserError(_('Finance must be configured and included in To before confirmation.'))
        if event == 'request' and not to:
            raise UserError(_('Select at least one approval recipient.'))
        def addresses(users):
            result = []
            for user in users:
                email = tools.email_normalize(user.partner_id.email or '')
                if not user.active or user.share or not email:
                    raise UserError(_('Invalid internal recipient or missing email: %s') % user.name)
                if email not in result:
                    result.append(email)
            return result
        to_email = addresses(to)
        cc_email = [e for e in addresses(cc) if e not in to_email]
        if event == 'confirm':
            order.with_context(validate_analytic=True, send_email=False).action_confirm()
        elif event == 'sent':
            order.with_context(validate_analytic=True).action_quotation_sent()
        messages = {'request': 'Please review the quotation and record the applicable approvals in Odoo.',
                    'sent': 'The Proposal Lead has marked the quotation as released to the customer.',
                    'confirm': 'The Sales Order is confirmed. Finance: please commence invoicing in accordance with the agreed commercial terms.'}
        url = '%s/web#id=%s&model=sale.order&view_type=form' % (order.get_base_url(), order.id)
        body = Markup('<p>%s</p><p><a href="%s">%s</a></p>') % (messages[event], url, order.name)
        if self.adi_message:
            body += Markup('<p><strong>Additional instructions:</strong> %s</p>') % self.adi_message
        if to_email or cc_email:
            self.env['mail.mail'].sudo().create({'subject': self._adi_subject(), 'body_html': body,
                'email_to': ','.join(to_email), 'email_cc': ','.join(cc_email),
                'email_from': self.env.user.email_formatted or order.company_id.email_formatted,
                'auto_delete': False})
        note = Markup('<p><strong>%s</strong></p><p>To: %s<br/>CC: %s</p>') % (
            self._adi_subject(), ', '.join(to_email) or 'None', ', '.join(cc_email) or 'None')
        order.message_post(body=note + body, message_type='comment', subtype_xmlid='mail.mt_note')
        return {'type': 'ir.actions.act_window_close'}
