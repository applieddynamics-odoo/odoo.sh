# -----------------------------------------------------------------------------
# ADI Sales Order Customisations
# -----------------------------------------------------------------------------
# Purpose:
#   Extend standard Odoo Sales Orders to support ADI proposal management,
#   contract review and commercial processes.
#
# Design principles:
#   - Preserve standard Odoo functionality wherever possible.
#   - Replace Studio functionality progressively.
#   - Maintain independent and auditable approval records.
# -----------------------------------------------------------------------------

from markupsafe import Markup
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class SaleOrder(models.Model):
    """Extend Sales Orders with ADI commercial process functionality."""

    _inherit = 'sale.order'

    # -------------------------------------------------------------------------
    # Proposal ownership
    # -------------------------------------------------------------------------

    # Retain standard Salesperson behaviour but disable chatter tracking.
    user_id = fields.Many2one(
        tracking=False,
    )

    adi_proposal_lead_id = fields.Many2one(
        comodel_name='res.users',
        string='Proposal Lead',
        domain=[('active', '=', True), ('share', '=', False)],
        tracking=False,
        copy=False,
    )

    # -------------------------------------------------------------------------
    # Contract review approvals
    # -------------------------------------------------------------------------

    adi_proposal_approval_ids = fields.One2many(
        comodel_name='adi.sale.approval',
        inverse_name='adi_sale_order_id',
        string='Proposal Approvals',
        domain=[('adi_gate', '=', 'proposal')],
        copy=False,
    )

    adi_pov_approval_ids = fields.One2many(
        comodel_name='adi.sale.approval',
        inverse_name='adi_sale_order_id',
        string='Final Commercial Approval',
        domain=[('adi_gate', '=', 'pov')],
        copy=False,
    )

    # -------------------------------------------------------------------------
    # ORM overrides
    # -------------------------------------------------------------------------

    @api.model
    def default_get(self, fields_list):
        """
        Default Proposal Lead to the current user when opening a new
        quotation, independently of the standard Salesperson field.

        Avoid a field-level default so that historical records are not
        automatically populated during module installation or upgrade.
        """

        defaults = super().default_get(fields_list)

        if 'adi_proposal_lead_id' in fields_list:
            if not defaults.get('adi_proposal_lead_id'):
                defaults['adi_proposal_lead_id'] = self.env.uid

        return defaults

    @api.model_create_multi
    def create(self, vals_list):
        """
        Initialise Proposal Lead and contract review approval records
        for newly created Sales Orders.

        Historical records are excluded from automatic initialisation.
        Duplicated quotations receive independent approval records.
        """

        # Ensure Proposal Lead is populated when creating a Sales Order.
        # Preserve an explicitly selected user but replace a blank value.
        for vals in vals_list:
            if (self._adi_reporting_evidence_fields() | {'adi_historical_review_classification', 'adi_historical_review_summary'}).intersection(vals):
                raise AccessError(_('Reporting evidence cannot be supplied directly.'))
            if not vals.get('adi_proposal_lead_id'):
                vals['adi_proposal_lead_id'] = self.env.uid

        orders = super().create(vals_list)

        # Retrieve departmental approval requirements only.
        # Executive authorities do not generate approval records.
        approval_types = self.env[
            'adi.sale.approval.type'
        ].sudo().search([
            ('adi_gate', 'in', ['proposal', 'pov']),
        ])
        
        # Generate independent approval records for each new order.
        approval_vals = [
            {
                'adi_sale_order_id': order.id,
                'adi_approval_type_id': approval_type.id,
                'adi_sequence': approval_type.adi_sequence,
                'adi_mandatory': approval_type.adi_mandatory,
                'adi_allow_not_applicable': (
                    approval_type.adi_allow_not_applicable
                ),
            }
            for order in orders
            for approval_type in approval_types
        ]

        # Controlled creation without granting users direct create access
        # to approval records.
        if approval_vals:
            self.env['adi.sale.approval'].sudo().create(approval_vals)

        return orders
    # -------------------------------------------------------------------------
    # Contract review workflow
    # -------------------------------------------------------------------------


    # Historical cutover evidence; deliberately independent of current workflow dates.
    adi_historical_review_classification = fields.Selection([
        ('external', 'Approved outside Odoo'),
        ('transitional', 'Transitional historical approval'),
        ('legacy', 'Historical Odoo approval'),
        ('active', 'Quotation migrated from legacy process'),
        ('cancelled', 'Cancelled - excluded'),
    ], readonly=True, copy=False)
    adi_historical_review_summary = fields.Text(
        string='Reviewed historical evidence', readonly=True, copy=False)
    adi_lifecycle_inactive = fields.Boolean(compute='_compute_adi_lifecycle_inactive')
    adi_show_historical = fields.Boolean(compute='_compute_adi_lifecycle_inactive')

    @api.depends('state', 'x_studio_lifecycle', 'adi_historical_review_classification', 'adi_review_started')
    def _compute_adi_lifecycle_inactive(self):
        for order in self:
            order.adi_lifecycle_inactive = order._adi_lifecycle_blocks_workflow()
            order.adi_show_historical = bool(order.adi_historical_review_classification and (
                not order.adi_review_started and (order.adi_lifecycle_inactive or order.state == 'sale')))

    def _adi_lifecycle_blocks_workflow(self):
        self.ensure_one()
        return self.state in ('draft', 'sent') and (
            self.x_studio_lifecycle in ('Lost', 'Closed', 'Warranty') or
            (self.adi_historical_review_classification == 'active' and self.x_studio_lifecycle != 'In progress'))

    adi_can_adopt_historical = fields.Boolean(compute='_compute_adi_can_adopt_historical')

    @api.depends('adi_historical_review_classification', 'adi_review_started',
                 'state', 'x_studio_lifecycle', 'adi_proposal_lead_id', 'adi_proposal_approval_ids.adi_status',
                 'adi_proposal_approval_ids.adi_approved_by_name',
                 'adi_proposal_approval_ids.adi_approved_by_id',
                 'adi_proposal_approval_ids.adi_approval_date',
                 'adi_proposal_approval_ids.adi_approval_authority')
    @api.depends_context('uid')
    def _compute_adi_can_adopt_historical(self):
        for order in self:
            order.adi_can_adopt_historical = bool(
                order.adi_historical_review_classification == 'active'
                and order.state in ('draft', 'sent')
                and order.adi_proposal_lead_id
                and not order.adi_review_started
                and order._adi_has_workflow_authority()
                and len(order.adi_proposal_approval_ids) == 3
                and all(line.adi_approval_authority == 'legacy'
                        for line in order.adi_proposal_approval_ids)
                and order._adi_missing_gate() == [_("Send for Approval has not been completed")]
            )

    def action_adi_adopt_historical(self):
        self.ensure_one()
        self._adi_check_workflow('request')
        if not self.adi_can_adopt_historical:
            raise UserError(_('Only a migrated quotation with complete historical proposal approvals may be adopted.'))
        # This is a real, current acceptance of legacy evidence, not a backdated request.
        self._adi_start_review()
        self._adi_post_evidence(Markup(
            '<p><strong>Historical proposal approvals adopted</strong></p>'
            '<p>The authorised user reviewed and accepted the migrated proposal approvals. '
            'The current contract review process will apply to further progression.</p>'))
        return True

    adi_customer_po_received_date = fields.Date(string='PO Received Date', copy=False)
    adi_proposal_first_completed_at = fields.Datetime(copy=False, readonly=True)
    adi_proposal_completed_at = fields.Datetime(copy=False, readonly=True)
    adi_proposal_released_at = fields.Datetime(copy=False, readonly=True)
    adi_pov_verified_at = fields.Datetime(copy=False, readonly=True)
    adi_final_first_approved_at = fields.Datetime(copy=False, readonly=True)
    adi_final_approved_at = fields.Datetime(copy=False, readonly=True)
    adi_confirmed_at = fields.Datetime(copy=False, readonly=True)
    adi_compliance_at_confirmation = fields.Selection([('compliant', 'Compliant')], copy=False, readonly=True)
    adi_open_actions_at_confirmation = fields.Integer(copy=False, readonly=True)
    adi_escalation_kind = fields.Selection([('financial', 'Financial'), ('discretionary', 'Discretionary')], copy=False, readonly=True)

    @api.model
    def _adi_reporting_evidence_fields(self):
        return {'adi_proposal_first_completed_at', 'adi_proposal_completed_at', 'adi_proposal_released_at', 'adi_pov_verified_at', 'adi_final_first_approved_at', 'adi_final_approved_at', 'adi_confirmed_at', 'adi_compliance_at_confirmation', 'adi_open_actions_at_confirmation', 'adi_escalation_kind'}

    def _adi_check_po_dates(self):
        self.ensure_one()
        if not self.adi_customer_po_received_date:
            raise UserError(_('Enter the PO Received Date.'))
        if self.adi_customer_po_received_date > fields.Date.context_today(self):
            raise UserError(_('PO Received Date cannot be in the future.'))

    def _adi_record_approval_timestamp(self, gate):
        self.ensure_one()
        now = fields.Datetime.now()
        current, first = ('adi_proposal_completed_at', 'adi_proposal_first_completed_at') if gate == 'proposal' else ('adi_final_approved_at', 'adi_final_first_approved_at')
        super(SaleOrder, self).write({current: now, first: self[first] or now})

    def _adi_clear_approval_timestamp(self, gate):
        super(SaleOrder, self).write({'adi_proposal_completed_at' if gate == 'proposal' else 'adi_final_approved_at': False})

    adi_review_started = fields.Datetime(copy=False, readonly=True)
    adi_review_started_by_id = fields.Many2one("res.users", copy=False, readonly=True)
    adi_pov_started = fields.Datetime(copy=False, readonly=True)
    adi_workflow_allowed = fields.Boolean(compute='_compute_adi_workflow_allowed')
    adi_can_reset_final = fields.Boolean(compute='_compute_adi_can_reset_final')

    @api.depends_context('uid')
    def _compute_adi_can_reset_final(self):
        user = self.env.user
        allowed = bool(user.active and not user.share and self.env['adi.sale.approval.type'].sudo().search_count([
            ('adi_gate', '=', 'executive'), ('adi_code', 'in', ['ceo', 'coo']),
            ('adi_authorised_user_ids', 'in', [user.id]),
        ]))
        for order in self:
            order.adi_can_reset_final = allowed

    def action_adi_refresh_pov(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    adi_final_signed = fields.Boolean(compute='_compute_adi_final_signed')

    @api.depends('adi_pov_approval_ids.adi_status')
    def _compute_adi_final_signed(self):
        for order in self:
            order.adi_final_signed = any(line.adi_status == 'approved' for line in order.adi_pov_approval_ids)

    def _adi_has_workflow_authority(self):
        self.ensure_one()
        user = self.env.user
        return bool(not self._adi_lifecycle_blocks_workflow() and user.active and not user.share and user.has_group('sales_team.group_sale_salesman') and (
            self.adi_proposal_lead_id == user or self.env['adi.sale.approval.type'].sudo().search_count([
                ('adi_code', 'in', ['systems', 'software', 'commercial', 'final_commercial', 'ceo', 'coo']),
                ('adi_authorised_user_ids', 'in', [user.id])
            ])))

    @api.depends('adi_proposal_lead_id', 'state', 'x_studio_lifecycle', 'adi_historical_review_classification')
    @api.depends_context('uid')
    def _compute_adi_workflow_allowed(self):
        for order in self:
            order.adi_workflow_allowed = order._adi_has_workflow_authority()

    adi_pov_register_ids = fields.One2many('adi.sale.pov.action', 'adi_sale_order_id', copy=False)
    adi_pov_register_count = fields.Integer(compute='_compute_adi_pov_register_count')

    @api.depends('adi_pov_register_ids')
    def _compute_adi_pov_register_count(self):
        for order in self:
            order.adi_pov_register_count = len(order.adi_pov_register_ids)

    adi_pov_escalation_reason = fields.Text(copy=False, readonly=True)
    adi_pov_completed = fields.Boolean(copy=False, readonly=True)
    adi_pov_completed_by_id = fields.Many2one("res.users", copy=False, readonly=True)
    adi_pov_completed_date = fields.Date(copy=False, readonly=True)
    adi_pov_review_notes = fields.Text(string="Review notes", copy=False)
    adi_pov_action_snapshot = fields.Text(string="POV actions at approval", copy=False, readonly=True)
    adi_pov_live_summary = fields.Text(string="Outstanding POV actions", compute="_compute_adi_pov_live_summary")

    @api.depends("activity_ids", "activity_ids.summary", "activity_ids.user_id", "activity_ids.date_deadline")
    def _compute_adi_pov_live_summary(self):
        for order in self:
            order.adi_pov_live_summary = order._adi_pov_summary() or _("None")

    def _adi_pov_summary(self):
        return "\n".join("%s - %s - %s" % (a.summary or "", a.user_id.name, a.date_deadline.strftime("%d %b %Y")) for a in self._adi_pov_actions())

    adi_pov_material = fields.Boolean(string='Material price and availability verified', copy=False)
    adi_pov_capacity = fields.Boolean(string='Departmental load and capacity assessed', copy=False)
    adi_pov_risk = fields.Boolean(string='Risk assessment is current', copy=False)
    adi_pov_commercial = fields.Boolean(string='Commercial terms verified', copy=False)

    adi_proposal_ready = fields.Boolean(compute='_compute_adi_workflow_ready', compute_sudo=True)
    adi_confirm_ready = fields.Boolean(compute='_compute_adi_workflow_ready', compute_sudo=True)

    @api.depends('adi_customer_po_received_date', 'adi_review_started', 'adi_pov_completed', 'state', 'adi_proposal_approval_ids.adi_status',
                 'adi_proposal_approval_ids.adi_approved_by_id',
                 'adi_proposal_approval_ids.adi_approved_by_name',
                 'adi_proposal_approval_ids.adi_approval_date',
                 'adi_proposal_approval_ids.adi_approval_authority',
                 'adi_pov_approval_ids.adi_status',
                 'adi_pov_approval_ids.adi_approved_by_id',
                 'adi_pov_approval_ids.adi_approved_by_name',
                 'adi_pov_approval_ids.adi_approval_date',
                 'adi_pov_approval_ids.adi_approval_authority',
                 'activity_ids.activity_type_id', 'amount_untaxed', 'currency_id', 'adi_pov_approval_ids.adi_signed_amount', 'adi_pov_approval_ids.adi_signed_currency_id', 'adi_pov_approval_ids.adi_approval_type_id.adi_usd_limit', 'adi_pov_approval_ids.adi_approval_type_id.adi_gbp_limit')
    def _compute_adi_workflow_ready(self):
        for order in self:
            order.adi_proposal_ready = not order._adi_missing_gate()
            order.adi_confirm_ready = not order._adi_missing_gate(final=True)

    def _adi_missing_gate(self, final=False):
        self.ensure_one()
        order = self

        codes = ['systems', 'software', 'commercial']
        if final:
            codes.append('final_commercial')
        lines = (order.adi_proposal_approval_ids | order.adi_pov_approval_ids)
        missing = []
        if not order.adi_review_started:
            missing.append(_("Send for Approval has not been completed"))
        if final and (not order.adi_pov_completed or order.state != "sent"):
            missing.append(_("Purchase Order Verification"))
        for code in codes:
            line = lines.filtered(lambda r: r.adi_approval_type_id.adi_code == code)
            if len(line) != 1 or not (
                (line.adi_status == 'approved' or
                 (code != 'final_commercial' and line.adi_status == 'not_applicable'
                  and line.adi_allow_not_applicable))
                and line.adi_approved_by_name and line.adi_approval_date
                and line.adi_approval_authority
                and (line.adi_approved_by_id or line.adi_approval_authority == 'legacy')
            ):
                missing.append(code.replace('_', ' ').title())
        if final:
            if not order.adi_customer_po_received_date:
                missing.append(_('PO Received Date'))
            for approval in order.adi_pov_approval_ids.filtered(lambda r: r.adi_status == 'approved'):
                if approval.adi_approval_authority == 'departmental' and approval._adi_requires_executive():
                    missing.append(_('Executive financial approval required'))
                if approval.adi_signed_currency_id and (approval.adi_signed_currency_id != order.currency_id or order.currency_id.compare_amounts(order.amount_untaxed, approval.adi_signed_amount) > 0):
                    missing.append(_('Order value or currency changed after approval'))
        return missing

    def _adi_check_gate(self, final=False):
        for order in self:
            missing = order._adi_missing_gate(final=final)
            if missing:
                raise UserError(_('Contract review incomplete for %s: %s') %
                                (order.name, ', '.join(missing)))

    def _adi_check_workflow(self, event):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self.env.user.has_group('sales_team.group_sale_salesman'):
            raise AccessError(_('Sales access is required.'))
        if self.state not in ('draft', 'sent'):
            raise UserError(_('This action requires an open quotation.'))
        if self._adi_lifecycle_blocks_workflow():
            raise UserError(_('Return the quotation to In progress before processing approvals.'))
        if not self._adi_has_workflow_authority():
            raise AccessError(_('Workflow progression requires the Proposal Lead or an authorised reviewer.'))
        if event == 'revalidate':
            self._adi_check_gate()
        if event == 'request' and not self._adi_missing_gate():
            raise UserError(_('Proposal approvals are complete. Request revalidation instead.'))
        if event == 'sent':
            if self.state != 'draft':
                raise UserError(_('The quotation is already marked as sent.'))
            self._adi_check_gate()
        if event == 'confirm':
            self._adi_check_gate(final=True)
            self._adi_check_po_dates()

    def _adi_open_workflow(self, event):
        self._adi_check_workflow(event)
        wizard = self.env['adi.sale.workflow.wizard'].create(
            self.env['adi.sale.workflow.wizard']._adi_defaults(self, event))
        return {'type': 'ir.actions.act_window', 'name': wizard._adi_subject(),
                'res_model': wizard._name, 'res_id': wizard.id,
                'view_mode': 'form', 'target': 'new',
                'context': dict(self.env.context, validate_analytic=True)}

    def action_adi_request_approval(self):
        return self._adi_open_workflow('request')

    def action_adi_request_outstanding(self):
        return self._adi_open_workflow('request')

    def action_adi_revalidate(self):
        return self._adi_open_workflow('revalidate')

    def action_adi_mark_sent(self):
        return self._adi_open_workflow('sent')

    def action_adi_confirm(self):
        return self._adi_open_workflow('confirm')

    def action_quotation_sent(self):
        for order in self:
            order._adi_check_workflow('sent')
        return super().action_quotation_sent()

    def action_confirm(self):
        for order in self:
            order._adi_check_workflow('confirm')
        return super().action_confirm()


    def _adi_start_review(self):
        self._adi_check_workflow('request')
        if not self.adi_review_started:
            super(SaleOrder, self).write({'adi_review_started': fields.Datetime.now(), 'adi_review_started_by_id': self.env.uid})

    def _adi_check_pov_user(self):
        self.ensure_one()
        self.check_access_rights('write')
        self.check_access_rule('write')
        if self.state not in ('sent', 'sale') or not self._adi_has_workflow_authority():
            raise UserError(_('POV requires a sent quotation or Sales Order and workflow authority.'))

    def action_adi_start_pov(self):
        self._adi_check_pov_user()
        self._adi_check_gate()
        if self.state != 'sent' or self.adi_final_signed:
            raise UserError(_('POV can only be initiated once on a sent quotation.'))
        if not self.adi_pov_started:
            super(SaleOrder, self).write({'adi_pov_started': fields.Datetime.now()})
        return {'type': 'ir.actions.act_window', 'name': _('Purchase Order Verification'), 'res_model': 'adi.sale.pov.check.wizard', 'view_mode': 'form', 'target': 'new', 'context': dict(self.env.context, default_adi_order_id=self.id, **{'default_' + name: self[name] for name in ('adi_pov_material', 'adi_pov_capacity', 'adi_pov_risk', 'adi_pov_commercial', 'adi_pov_review_notes', 'adi_customer_po_received_date')})}

    def _adi_check_pov(self):
        self._adi_check_pov_user()
        self._adi_check_gate()
        if self.state != 'sent' or not (self.adi_pov_started or self.adi_pov_completed):
            raise UserError(_('Initiate Purchase Order Verification first.'))
        if not all(self[name] for name in ('adi_pov_material', 'adi_pov_capacity', 'adi_pov_risk', 'adi_pov_commercial')):
            raise UserError(_('Complete all four POV checks.'))
        self._adi_check_po_dates()

    def _adi_record_pov(self):
        self._adi_check_pov()
        if not self.adi_pov_completed:
            super(SaleOrder, self).write({'adi_pov_verified_at': fields.Datetime.now(), 'adi_pov_completed': True, 'adi_pov_completed_by_id': self.env.uid, 'adi_pov_completed_date': fields.Date.context_today(self), 'adi_pov_action_snapshot': self._adi_pov_summary() or _('None')})

    def _adi_snapshot_register(self):
        for entry in self.sudo().adi_pov_register_ids:
            entry.write({'adi_status_at_approval': entry.adi_status})

    def action_adi_complete_pov(self):
        self.ensure_one()
        return self.adi_pov_approval_ids.action_approve()

    def _adi_pov_actions(self):
        self.ensure_one()
        return self.sudo().activity_ids.filtered(lambda a: a.activity_type_id == self.env.ref('adi_salesorder_custom.activity_type_pov'))

    def action_adi_pov_action(self):
        self._adi_check_pov_user()
        if not self.adi_pov_started or self.adi_pov_completed or self.state != 'sent':
            raise UserError(_('POV actions can only be created during verification.'))
        return self._adi_open_pov_wizard('action')

    def action_adi_reset_pov(self):
        raise UserError(_('Completed original purchase order verification cannot be reset.'))

    def _adi_open_pov_wizard(self, mode):
        return {'type': 'ir.actions.act_window',
                'res_model': 'adi.sale.pov.wizard',
                'view_mode': 'form', 'target': 'new',
                'name': _('Add POV Action') if mode == 'action' else _('Reset POV'),
                'context': dict(self.env.context, default_adi_order_id=self.id,
                                default_adi_mode=mode, default_adi_user_id=False)}

    def _adi_reset_pov(self, reason):
        raise UserError(_('Completed original purchase order verification cannot be reset.'))

    def _adi_notify_proposal_ready(self):
        self.ensure_one()
        lead = self.adi_proposal_lead_id.sudo()
        if not lead.active or lead.share or not lead.partner_id.email:
            self.message_post(body=Markup('<p><strong style="color: #008c95;">%s</strong></p><p>%s</p>') % (_('Proposal approvals complete'), _('Proposal Lead email unavailable.')), subtype_xmlid='mail.mt_note')
            return
        self.env['adi.sale.workflow.wizard']._adi_send_internal(self, 'Proposal approvals complete',
            _('All proposal approvals are complete. The quotation is ready for release.'), lead, self.env['res.users'].browse())

    def _adi_post_evidence(self, body):
        self.ensure_one()
        message = self.message_post(body=body, message_type='comment', subtype_xmlid='mail.mt_note')
        message.sudo().write({'adi_contract_evidence': True})
        return message

    def _adi_save_pov_checks(self, vals):
        self.ensure_one()
        self._adi_check_pov_user()
        if self.state != "sent" or not self.adi_pov_started or self.adi_pov_completed:
            raise UserError(_("POV checks are editable only during verification."))
        return super(SaleOrder, self).write(vals)

    def _adi_escalate_pov(self, reason, kind):
        self._adi_check_pov()
        if self.adi_final_signed:
            raise UserError(_('POV is already approved.'))
        self._adi_record_pov()
        super(SaleOrder, self).write({'adi_pov_escalation_reason': reason, 'adi_escalation_kind': kind})

    def write(self, vals):
        protected = {'adi_pov_escalation_reason','adi_pov_action_snapshot','adi_pov_started','adi_review_started','adi_review_started_by_id','adi_pov_completed','adi_pov_completed_by_id','adi_pov_completed_date'}
        protected.update(self._adi_reporting_evidence_fields())
        protected.update({'adi_historical_review_classification', 'adi_historical_review_summary'})
        if protected.intersection(vals):
            raise AccessError(_('Workflow evidence cannot be edited directly.'))
        if set(vals).intersection({'adi_pov_material','adi_pov_capacity','adi_pov_risk','adi_pov_commercial'}):
            raise AccessError(_('Use the POV verification wizard to change checks.'))

        if {'adi_customer_po_received_date'}.intersection(vals):
            for order in self:
                if order.adi_confirmed_at or (order.adi_pov_completed and order.state != 'sale' and order.adi_pov_verified_at):
                    if any(key in vals and fields.Date.to_date(vals[key]) != order[key] for key in ('adi_customer_po_received_date',)):
                        raise UserError(_('PO Received Date is locked after verification for new-process orders.'))
        # Guard direct state writes as well as standard action methods.
        if vals.get('state') in ('sent', 'sale'):
            for order in self:
                if order.state != vals['state']:
                    order._adi_check_workflow('confirm' if vals['state'] == 'sale' else 'sent')
        transitions = {order.id: len(order._adi_pov_actions()) for order in self if vals.get('state') == 'sale' and order.state != 'sale'}
        releases = self.filtered(lambda o: vals.get('state') == 'sent' and o.state != 'sent')
        previous = {order.id: order.adi_proposal_lead_id for order in self} if 'adi_proposal_lead_id' in vals else {}
        reopening = self.filtered(lambda o: o._adi_lifecycle_blocks_workflow() and
            o.adi_historical_review_classification == 'active' and not o.adi_review_started) if vals.get('x_studio_lifecycle') == 'In progress' else self.browse()
        result = super().write(vals)
        for order in reopening:
            # Archived decisions are not automatically valid on reopening.
            (order.adi_proposal_approval_ids | order.adi_pov_approval_ids)._adi_reopen_historical()
        now = fields.Datetime.now()
        for order in releases:
            if not order.adi_proposal_released_at:
                super(SaleOrder, order).write({'adi_proposal_released_at': now})
        for order in self:
            if order.id in transitions and not order.adi_confirmed_at:
                super(SaleOrder, order).write({'adi_confirmed_at': now, 'adi_compliance_at_confirmation': 'compliant', 'adi_open_actions_at_confirmation': transitions[order.id]})
            if order.id in previous and previous[order.id] != order.adi_proposal_lead_id:
                order._adi_post_evidence(Markup('<p><strong>Proposal Lead changed:</strong> %s → %s</p>') % (
                    previous[order.id].name or _('Not assigned'), order.adi_proposal_lead_id.name or _('Not assigned')))
        return result
