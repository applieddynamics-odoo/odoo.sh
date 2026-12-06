from markupsafe import Markup
from odoo import _, api, fields, models, tools
from odoo.exceptions import UserError


class SaleWorkflowWizard(models.TransientModel):
    _name = 'adi.sale.workflow.wizard'
    _description = 'ADI Sales Workflow Wizard'

    adi_order_id = fields.Many2one('sale.order', required=True, readonly=True, ondelete='cascade')
    adi_event = fields.Selection([('request', 'Send for Approval'), ('sent', 'Mark Quotation as Sent'),
                                  ('confirm', 'Confirm Sales Order'), ('revalidate', 'Request Revalidation')], required=True, readonly=True)
    adi_to_ids = fields.Many2many('res.users', 'adi_workflow_to_rel', 'wizard_id', 'user_id',
                                 string='To - Action required', domain=[('active', '=', True), ('share', '=', False)])
    adi_systems_ids = fields.Many2many('res.users', 'adi_workflow_systems_rel', 'wizard_id', 'user_id', string='Systems Approval')
    adi_systems_eligible_ids = fields.Many2many('res.users', compute='_compute_discipline_recipients')
    adi_systems_required = fields.Boolean(compute='_compute_discipline_recipients')
    adi_software_ids = fields.Many2many('res.users', 'adi_workflow_software_rel', 'wizard_id', 'user_id', string='Software Approval')
    adi_software_eligible_ids = fields.Many2many('res.users', compute='_compute_discipline_recipients')
    adi_software_required = fields.Boolean(compute='_compute_discipline_recipients')
    adi_commercial_ids = fields.Many2many('res.users', 'adi_workflow_commercial_rel', 'wizard_id', 'user_id', string='Commercial Approval')
    adi_commercial_eligible_ids = fields.Many2many('res.users', compute='_compute_discipline_recipients')
    adi_commercial_required = fields.Boolean(compute='_compute_discipline_recipients')
    adi_cc_ids = fields.Many2many('res.users', 'adi_workflow_cc_rel', 'wizard_id', 'user_id',
                                 string='CC - For information', domain=[('active', '=', True), ('share', '=', False)])
    adi_review_type_ids = fields.Many2many('adi.sale.approval.type', string='Disciplines', domain=[('adi_gate', 'in', ['proposal', 'pov'])])
    adi_due_date = fields.Date(string='Due date', default=fields.Date.context_today)
    adi_message = fields.Text(string='Additional instructions')

    adi_ack_pov = fields.Boolean(string='I acknowledge outstanding POV actions and agree to proceed')
    adi_pov_action_summary = fields.Text(compute='_compute_pov_actions')

    @api.depends('adi_order_id', 'adi_order_id.adi_proposal_approval_ids.adi_status')
    def _compute_discipline_recipients(self):
        for wizard in self:
            for code in ('systems', 'software', 'commercial'):
                lines = wizard.adi_order_id.adi_proposal_approval_ids.sudo().filtered(lambda l: l.adi_status == 'to_review' and l.adi_approval_type_id.adi_code == code)
                wizard['adi_%s_required' % code] = bool(lines)
                wizard['adi_%s_eligible_ids' % code] = lines.mapped('adi_approval_type_id.adi_authorised_user_ids').filtered(lambda u: u.active and not u.share)

    @api.depends('adi_order_id', 'adi_order_id.activity_ids')
    def _compute_pov_actions(self):
        for wizard in self:
            wizard.adi_pov_action_summary = '\n'.join('%s - %s - %s' % (a.summary, a.user_id.name, a.date_deadline.strftime('%d %b %Y')) for a in wizard.adi_order_id._adi_pov_actions()) if wizard.adi_order_id else False

    @api.onchange('adi_review_type_ids')
    def _onchange_reviewers(self):
        if self.adi_event == 'revalidate':
            reviewers = self.adi_review_type_ids.sudo().mapped('adi_authorised_user_ids').filtered(lambda u: u.active and not u.share)
            self.adi_to_ids = [(6, 0, reviewers.ids)]

    @api.model
    def _adi_defaults(self, order, event):
        types = self.env['adi.sale.approval.type'].sudo().search([])
        def users(codes):
            return types.filtered(lambda t: t.adi_code in codes).mapped('adi_authorised_user_ids')
        to = self.env['res.users'].sudo().browse()
        cc = to
        if event == 'revalidate':
            cc = to
        if event == 'request':
            to = users(order.adi_proposal_approval_ids.filtered(lambda l: l.adi_status == 'to_review').mapped('adi_approval_type_id.adi_code'))
            cc = users(['coo'])
        elif event == 'sent':
            to = order.adi_proposal_lead_id.sudo()
        elif event == 'confirm':
            to = users(['finance'])
            cc = users(['ceo', 'coo']) | (order.adi_proposal_approval_ids | order.adi_pov_approval_ids).sudo().mapped('adi_approved_by_id')
        to = to.filtered(lambda u: u.active and not u.share and (event in ('confirm', 'sent') or u.id != self.env.uid))
        cc = (cc - to).filtered(lambda u: u.active and not u.share and u.id != self.env.uid)
        vals = {'adi_order_id': order.id, 'adi_event': event,
                'adi_to_ids': [(6, 0, to.ids)], 'adi_cc_ids': [(6, 0, cc.ids)]}
        if event == 'request':
            for code in ('systems', 'software', 'commercial'):
                vals['adi_%s_ids' % code] = [(6, 0, (users([code]) & to).ids)] if code in order.adi_proposal_approval_ids.filtered(lambda l: l.adi_status == 'to_review').mapped('adi_approval_type_id.adi_code') else [(6, 0, [])]
        return vals

    def _adi_subject(self):
        self.ensure_one()
        labels = {'request': 'Proposal Approval Required', 'sent': 'Proposal Released', 'confirm': 'Sales Order Confirmed', 'revalidate': 'Request Revalidation'}
        return '%s - %s' % (self.adi_order_id.name, labels[self.adi_event])

    def action_execute(self):
        self.ensure_one()
        order = self.adi_order_id
        event = self.adi_event
        order._adi_check_workflow(event)
        if event == 'revalidate':
            return self._adi_schedule_revalidation(order)
        to = self.adi_to_ids.sudo()
        if event == 'request':
            to = self.env['res.users'].sudo().browse()
            for code in ('systems', 'software', 'commercial'):
                selected = self['adi_%s_ids' % code].sudo()
                if not selected <= self['adi_%s_eligible_ids' % code].sudo():
                    raise UserError(_('Invalid or no longer eligible approval recipient for %s.') % code)
                to |= selected
        cc = self.adi_cc_ids.sudo() - to
        if event == 'request':
            coo = self.env['adi.sale.approval.type'].sudo().search([('adi_code', '=', 'coo')]).mapped('adi_authorised_user_ids').filtered(lambda u: u.active and not u.share and u.id != self.env.uid)
            if not coo <= (to | cc):
                raise UserError(_('Include the configured COO recipients in the approval notification.'))
        if event == 'confirm':
            finance = self.env['adi.sale.approval.type'].sudo().search([('adi_code', '=', 'finance')]).adi_authorised_user_ids
            if not finance or not finance <= to:
                raise UserError(_('Finance must be configured and included in To before confirmation.'))
        if event == 'sent' and order.adi_proposal_lead_id not in (to | cc):
            raise UserError(_('Include the Proposal Lead in the release notification.'))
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
        reminder = event == 'request' and bool(order.adi_review_started)
        if event == 'request':
            order._adi_start_review()
        if event == 'confirm':
            if order._adi_pov_actions() and not self.adi_ack_pov:
                raise UserError(_('Acknowledge outstanding POV actions before confirmation.'))
            order.with_context(validate_analytic=True, send_email=False, tracking_disable=True).action_confirm()
        elif event == 'sent':
            order.with_context(validate_analytic=True, tracking_disable=True).action_quotation_sent()
        messages = {'request': 'Please review the quotation and record the applicable approvals in Odoo.',
                    'sent': 'The quotation has been marked as released to the customer.',
                    'confirm': 'The Sales Order is confirmed. Finance: please commence invoicing in accordance with the agreed commercial terms.'}
        url = '%s/web#id=%s&model=sale.order&view_type=form' % (order.get_base_url(), order.id)
        body = Markup('<p>%s</p><p><a href="%s">%s</a></p>') % (messages[event], url, order.name)
        if self.adi_message:
            body += Markup('<p><strong>Additional instructions:</strong> %s</p>') % self.adi_message
        # One linked message, with a separate email body on its delegated mail.
        # Explicit recipients only: do not invoke follower notification fan-out.
        partners = (to | cc).mapped('partner_id')
        note_template = Markup('<p>%s</p>') if reminder else Markup('<p><strong style="color: #008c95;">%s</strong></p>')
        note = note_template % {'request': 'Outstanding Proposal Approvals requested' if reminder else 'Proposal Approval requested', 'sent': 'Proposal released', 'confirm': 'Sales Order confirmed'}[event]
        if self.adi_message and event != 'request':
            note += Markup('<p>%s</p>') % self.adi_message
        message = self.env['mail.message'].sudo().create({
            'model': order._name, 'res_id': order.id,
            'subject': self._adi_subject(), 'body': note, 'adi_contract_evidence': True,
            'message_type': 'comment', 'subtype_id': self.env.ref('mail.mt_note').id,
            'author_id': self.env.user.partner_id.id,
            'partner_ids': [(6, 0, partners.ids)],
        })
        if to_email or cc_email:
            mail = self.env['mail.mail'].sudo().create({
                'mail_message_id': message.id, 'body_html': body,
                'email_to': ','.join(to_email), 'email_cc': ','.join(cc_email),
                'email_from': self.env.user.email_formatted or order.company_id.email_formatted,
                'auto_delete': False, 'is_notification': True,
            })
            self.env['mail.notification'].sudo().create([
                {'mail_message_id': mail.mail_message_id.id, 'mail_mail_id': mail.id,
                 'res_partner_id': partner.id, 'notification_type': 'email',
                 'notification_status': 'ready'} for partner in partners
            ])
        return {'type': 'ir.actions.act_window_close'}

    @api.model
    def _adi_send_internal(self, order, subject, instructions, to, cc, chatter=True):
        users = (to | cc).sudo().filtered(lambda u: u.active and not u.share and tools.email_normalize(u.partner_id.email or ''))
        partners = users.mapped('partner_id')
        if chatter:
            if subject == 'Proposal approvals complete':
                note = Markup('<p><strong style="color: #008c95;">%s</strong></p>') % subject
            elif subject == _('Executive approval required'):
                note = Markup('<p>%s</p><p>%s</p>') % (_('POV: Executive approval requested'), instructions)
            elif subject.startswith(_('Revalidation required:')):
                note = Markup('<p>%s</p><p>%s</p>') % (subject, instructions)
            elif subject == _('Revalidation complete'):
                prefix = _('Contract review revalidation: %s').split('%s', 1)[0]
                detail = instructions[len(prefix):] if prefix and instructions.startswith(prefix) else instructions
                note = Markup('<p>%s: %s</p>') % (subject, detail)
            else:
                note = Markup('<p>%s</p>') % subject
            message = self.env['mail.message'].sudo().create({
                'model': order._name, 'res_id': order.id, 'subject': '%s - %s' % (order.name, subject),
                'body': note, 'adi_contract_evidence': True,
                'message_type': 'comment', 'subtype_id': self.env.ref('mail.mt_note').id,
                'author_id': self.env.user.partner_id.id, 'partner_ids': [(6, 0, partners.ids)],
            })
        if partners:
            url = '%s/web#id=%s&model=sale.order&view_type=form' % (order.get_base_url(), order.id)
            mail = self.env['mail.mail'].sudo().create({
                **({'mail_message_id': message.id} if chatter else {'subject': '%s - %s' % (order.name, subject)}),
                'body_html': Markup('<p>%s</p><p><a href="%s">%s</a></p>') % (instructions, url, order.name),
                'email_to': ','.join(dict.fromkeys((to & users).mapped('partner_id.email'))),
                'email_cc': ','.join(dict.fromkeys(((cc - to) & users).mapped('partner_id.email'))),
                'email_from': self.env.user.email_formatted or order.company_id.email_formatted,
                'auto_delete': False, 'is_notification': True,
            })
            self.env['mail.notification'].sudo().create([
                {'mail_message_id': mail.mail_message_id.id, 'mail_mail_id': mail.id, 'res_partner_id': partner.id,
                 'notification_type': 'email', 'notification_status': 'ready'} for partner in partners])

    def _adi_schedule_revalidation(self, order):
        reason = (self.adi_message or '').strip()
        types = self.adi_review_type_ids.sudo()
        users = self.adi_to_ids.sudo()
        if not reason or not types or not users or not self.adi_due_date:
            raise UserError(_('Select disciplines, reviewers, due date and enter a reason.'))
        if any(t.adi_gate not in ('proposal', 'pov') for t in types):
            raise UserError(_('Select departmental approval disciplines only.'))
        if any(not u.active or u.share for u in users):
            raise UserError(_('Reviewers must be active internal users.'))
        executives = self.env['adi.sale.approval.type'].sudo().search([('adi_code', 'in', ['ceo', 'coo'])]).mapped('adi_authorised_user_ids')
        for user in users:
            applicable = types.filtered(lambda t: user in t.adi_authorised_user_ids or user in executives)
            if not applicable:
                raise UserError(_('Reviewer is not authorised for the selected disciplines: %s') % user.name)
        for t in types:
            if not (users & (t.adi_authorised_user_ids | executives)):
                raise UserError(_('Select an authorised reviewer for %s.') % t.adi_name)
        activity_type = self.env.ref('adi_salesorder_custom.activity_type_revalidation')
        existing = order.sudo().activity_ids.filtered(lambda a: a.activity_type_id == activity_type)
        if existing.filtered(lambda a: not a.adi_review_type_id or a.adi_review_type_id in types):
            raise UserError(_('An outstanding revalidation already exists for a selected discipline. Complete it first.'))
        for t in types:
            reviewers = users & t.adi_authorised_user_ids
            original = (order.adi_proposal_approval_ids | order.adi_pov_approval_ids).sudo().filtered(lambda a: a.adi_approval_type_id == t).mapped('adi_approved_by_id').filtered(lambda u: u.active and not u.share and u in (t.adi_authorised_user_ids | executives))[:1]
            owner = original or (reviewers or (users & executives)).sorted('id')[:1]
            recipients = (users & (t.adi_authorised_user_ids | executives)) | owner
            order.activity_schedule('adi_salesorder_custom.activity_type_revalidation',
                user_id=owner.id, date_deadline=self.adi_due_date,
                adi_review_type_id=t.id,
                adi_requested_reviewer_ids=[(6, 0, recipients.ids)],
                summary=_('Contract review revalidation: %s') % t.adi_name,
                note=Markup('<p>%s</p><p>%s: %s</p>') % (reason, _('Requested reviewers'), ', '.join(recipients.mapped('name'))))
            self._adi_send_internal(order, _('Revalidation required: %s') % t.adi_name, _('Due: %s. Instructions: %s') % (self.adi_due_date.strftime('%d %b %Y'), reason), recipients, self.env['res.users'].browse())
        return {'type': 'ir.actions.act_window_close'}
