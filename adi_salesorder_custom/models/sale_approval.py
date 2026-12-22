# -----------------------------------------------------------------------------
# ADI Sales Contract Review Approvals
# -----------------------------------------------------------------------------
# Purpose:
#   Maintain independent and auditable contract review approval records.
#
# Design principles:
#   - Validate approval authority at ORM level.
#   - Prevent unauthorised self-approval.
#   - Capture and protect approval evidence.
#   - Maintain an internal chatter audit trail.
# -----------------------------------------------------------------------------

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class SaleApproval(models.Model):
    """Maintain individual contract review approval records."""

    _name = 'adi.sale.approval'
    _description = 'ADI Sales Approval'
    _order = 'adi_sequence, id'
    _rec_name = 'adi_approval_type_id'

    # -------------------------------------------------------------------------
    # Sales Order relationship
    # -------------------------------------------------------------------------

    adi_sale_order_id = fields.Many2one(
        comodel_name='sale.order',
        string='Sales Order',
        required=True,
        ondelete='cascade',
        index=True,
        copy=False,
    )

    # -------------------------------------------------------------------------
    # Approval definition
    # -------------------------------------------------------------------------

    adi_approval_type_id = fields.Many2one(
        comodel_name='adi.sale.approval.type',
        string='Discipline',
        required=True,
        ondelete='restrict',
        index=True,
    )

    adi_gate = fields.Selection(
        related='adi_approval_type_id.adi_gate',
        string='Approval Gate',
        store=True,
        readonly=True,
    )

    adi_sequence = fields.Integer(
        string='Sequence',
        default=10,
    )

    adi_mandatory = fields.Boolean(
        string='Mandatory',
        default=True,
    )

    adi_allow_not_applicable = fields.Boolean(
        string='Allow Not Applicable',
        default=False,
    )

    # -------------------------------------------------------------------------
    # Approval decision
    # -------------------------------------------------------------------------

    adi_status = fields.Selection(
        selection=[
            ('to_review', 'To be reviewed'),
            ('approved', 'Approved'),
            ('not_applicable', 'Not applicable'),
        ],
        string='Status',
        required=True,
        default='to_review',
        copy=False,
    )

    # -------------------------------------------------------------------------
    # Approval evidence
    # -------------------------------------------------------------------------

    adi_approved_by_id = fields.Many2one(
        comodel_name='res.users',
        string='Approved By',
        ondelete='restrict',
        readonly=True,
        copy=False,
    )

    adi_approved_by_name = fields.Char(
        string='Name',
        readonly=True,
        copy=False,
    )

    adi_approved_at = fields.Datetime(readonly=True, copy=False)
    adi_first_approved_at = fields.Datetime(readonly=True, copy=False)

    adi_approval_date = fields.Date(
        string='Date',
        readonly=True,
        copy=False,
    )

    adi_first_approval_date = fields.Date(
        string='First Approval Date',
        readonly=True,
        copy=False,
    )

    adi_approval_authority = fields.Selection(
        selection=[
            ('departmental', 'Departmental'),
            ('ceo', 'CEO'),
            ('coo', 'COO'),
            ('legacy', 'Historical Approval'),
        ],
        string='Authority',
        readonly=True,
        copy=False,
    )

    adi_signed_amount = fields.Float(readonly=True, copy=False)
    adi_signed_currency_id = fields.Many2one('res.currency', readonly=True, copy=False)
    adi_signed_limit = fields.Float(readonly=True, copy=False)

    def _adi_limit(self):
        self.ensure_one()
        currency = self.adi_sale_order_id.currency_id.name
        config = self.adi_approval_type_id.sudo()
        return {'USD': config.adi_usd_limit, 'GBP': config.adi_gbp_limit}.get(currency, 0.0)

    def _adi_requires_executive(self):
        self.ensure_one()
        limit = self._adi_limit()
        return not limit or self.adi_sale_order_id.currency_id.compare_amounts(self.adi_sale_order_id.amount_untaxed, limit) >= 0

    adi_comments = fields.Text(
        string='Comments',
        copy=False,
    )

    # -------------------------------------------------------------------------
    # Database constraints
    # -------------------------------------------------------------------------

    _sql_constraints = [
        (
            'adi_order_approval_type_unique',
            'unique(adi_sale_order_id, adi_approval_type_id)',
            'Each approval type can only occur once per Sales Order.',
        ),
    ]

    # -------------------------------------------------------------------------
    # Approval authority validation
    # -------------------------------------------------------------------------

    def _get_approval_authority(self):
        """
        Determine the authority under which the current user may approve.

        Executive authority takes precedence over departmental authority
        and permits self-approval.
        """

        self.ensure_one()

        user = self.env.user
        order = self.adi_sale_order_id
        approval_type = self.adi_approval_type_id

        if not user.active or user.share:
            raise AccessError(_(
                "Only active internal users may approve Sales Orders."
            ))

        if not order.adi_proposal_lead_id:
            raise UserError(_(
                "A Proposal Lead must be assigned before "
                "an approval can be recorded."
            ))

        # Check centrally configured executive authorities.
        executive_authorities = self.env[
            'adi.sale.approval.type'
        ].sudo().search([
            ('adi_gate', '=', 'executive'),
            ('adi_code', 'in', ['ceo', 'coo']),
            ('adi_authorised_user_ids', 'in', [user.id]),
        ], order='adi_sequence, id', limit=1)

        if executive_authorities:
            return executive_authorities.adi_code

        if self.adi_gate == "pov" and (self._adi_requires_executive() or order.adi_pov_escalation_reason):
            raise AccessError(_("Executive approval is required for this order value or currency."))

        # Check departmental authority.
        if user.id not in approval_type.sudo().adi_authorised_user_ids.ids:
            raise AccessError(_(
                "You are not an authorised signatory for %s."
            ) % approval_type.adi_name)

        # Departmental signatories cannot approve their own proposals.
        if order.adi_proposal_lead_id == user:
            raise UserError(_(
                "You cannot approve a proposal for which you are "
                "the Proposal Lead."
            ))

        return 'departmental'

    # -------------------------------------------------------------------------
    # Approval audit trail
    # -------------------------------------------------------------------------

    def _post_approval_note(self):
        """Record the completed approval decision in internal chatter."""

        self.ensure_one()

        status_labels = dict(self._fields['adi_status'].selection)
        authority_labels = dict(
            self._fields['adi_approval_authority'].selection
        )

        order = self.adi_sale_order_id
        date = self.adi_approval_date.strftime('%d %b %Y')
        authority = authority_labels[self.adi_approval_authority]
        if self.adi_gate == 'pov':
            wording = 'Verified and approved' if order.adi_pov_completed_by_id == self.adi_approved_by_id else 'Approved'
            body = Markup('<p><strong style="color: #008c95;">POV: %s by %s (%s): %s</strong></p>') % (wording, self.adi_approved_by_name, authority, date)
        else:
            body = Markup('<p><strong>Contract Review:</strong> %s - %s by %s (%s): %s</p>') % (self.adi_approval_type_id.adi_name, status_labels[self.adi_status], self.adi_approved_by_name, authority, date)

        if self.adi_comments:
            body += Markup(
                "<p><strong>Comments:</strong> %s</p>"
            ) % self.adi_comments

        self.adi_sale_order_id._adi_post_evidence(body)

    # -------------------------------------------------------------------------
    # Approval actions
    # -------------------------------------------------------------------------

    adi_discipline_display = fields.Char(compute='_compute_adi_discipline_display')

    @api.depends('adi_gate', 'adi_approval_type_id.adi_name')
    def _compute_adi_discipline_display(self):
        for record in self:
            record.adi_discipline_display = ('Commercial' if record.adi_gate == 'pov'
                                             else record.adi_approval_type_id.adi_name)

    def action_approve(self):
        """Record an approval and refresh the approval record."""

        self.ensure_one()

        if self.adi_gate == 'pov':
            self._get_approval_authority()
            self.adi_sale_order_id._adi_check_pov()
            return {'type': 'ir.actions.act_window', 'name': _('Final Commercial Approval'),
                    'res_model': 'adi.sale.final.approval.wizard', 'view_mode': 'form', 'target': 'new',
                    'context': dict(self.env.context, default_adi_approval_id=self.id)}
        self.write({'adi_status': 'approved'})

        return False

    def action_not_applicable(self):
        """Record a not applicable decision."""

        self.ensure_one()

        self.write({
            'adi_status': 'not_applicable',
        })

        return False

    # -------------------------------------------------------------------------
    # Approval reset and comment actions
    # -------------------------------------------------------------------------

    def _check_reset_authority(self):
        """Validate record access and authority to reset an approval."""

        self.ensure_one()

        self.check_access_rights('write')
        self.check_access_rule('write')

        order = self.adi_sale_order_id
        order.check_access_rights('write')
        order.check_access_rule('write')

        user = self.env.user

        if not user.active or user.share:
            raise AccessError(_(
                "Only active internal users may reset approvals."
            ))

        if self.adi_sale_order_id.state not in ('draft', 'sent') or order._adi_lifecycle_blocks_workflow():
            raise UserError(_("Approvals are locked outside open quotations."))

        if self.adi_gate == 'proposal' and order.adi_final_signed:
            raise UserError(_('Proposal approvals are locked after Final Commercial Approval.'))

        if self.adi_status == 'to_review':
            raise UserError(_(
                "This approval is already awaiting review."
            ))

        if self.adi_gate == 'pov':
            if not order.adi_can_reset_final:
                raise AccessError(_('Only the CEO or COO may reset final approval.'))
            return

        # The original signatory may reset their own approval.
        if self.adi_approved_by_id == user:
            return

        # A currently authorised departmental signatory may reset.
        if user.id in (
            self.adi_approval_type_id.sudo().adi_authorised_user_ids.ids
        ):
            return

        # Executive authorities may reset any approval.
        executive_authority = self.env[
            'adi.sale.approval.type'
        ].sudo().search([
            ('adi_gate', '=', 'executive'),
            ('adi_code', 'in', ['ceo', 'coo']),
            ('adi_authorised_user_ids', 'in', [user.id]),
        ], limit=1)

        if executive_authority:
            return

        raise AccessError(_(
            "You are not authorised to reset this approval."
        ))

    def action_open_reset_wizard(self):
        """Open the approval reset justification wizard."""

        self.ensure_one()
        self._check_reset_authority()

        return {
            'type': 'ir.actions.act_window',
            'name': _('Reset Approval'),
            'res_model': 'adi.sale.approval.reset.wizard',
            'view_mode': 'form',
            'view_id': self.env.ref(
                'adi_salesorder_custom.'
                'view_sale_approval_reset_wizard_form'
            ).id,
            'target': 'new',
            'context': {
                'default_adi_approval_id': self.id,
            },
        }

    def _reset_approval(self, reason, pov_reset=False):
        """Reset an approval whilst preserving its audit history."""

        self.ensure_one()
        if pov_reset and self.adi_gate != 'pov':
            raise AccessError(_('Only final approval can be reset through POV.'))
        self._check_reset_authority()

        reason = (reason or '').strip()

        if not reason:
            raise UserError(_(
                "A reason must be provided to reset an approval."
            ))

        status_labels = dict(
            self._fields['adi_status'].selection
        )

        authority_labels = dict(
            self._fields['adi_approval_authority'].selection
        )

        # Capture previous approval evidence before clearing it.
        body = Markup(
            "<p><strong>Contract Review Approval Reset</strong></p>"
            "<ul>"
            "<li>Approval: %s - Previously %s</li>"
            "<li>Previous approval: %s - %s: %s</li>"
            "</ul>"
            "<p><strong>Reason for reset:</strong> %s</p>"
        ) % (
            self.adi_approval_type_id.adi_name,
            status_labels.get(self.adi_status, ''),
            self.adi_approved_by_name or 'Not recorded',
            authority_labels.get(
                self.adi_approval_authority,
                'Not recorded',
            ),
            (
                self.adi_approval_date.strftime('%d %b %Y')
                if self.adi_approval_date
                else 'Not recorded'
            ),
            reason,
        )

        if self.adi_comments:
            body += Markup(
                "<p><strong>Existing comments:</strong> %s</p>"
            ) % self.adi_comments

        # Use the parent ORM method only after reset validation.
        # Clear comments and preserve the original first approval date.
        super(SaleApproval, self).write({
            'adi_status': 'to_review',
            'adi_approved_by_id': False,
            'adi_approved_by_name': False,
            'adi_approval_date': False,
            'adi_approved_at': False,
            'adi_approval_authority': False,
            'adi_comments': False,
            'adi_signed_amount': 0, 'adi_signed_currency_id': False, 'adi_signed_limit': 0,
        })

        self.adi_sale_order_id._adi_clear_approval_timestamp(self.adi_gate)
        self.adi_sale_order_id._adi_post_evidence(body)

        return True

    # -------------------------------------------------------------------------
    # ORM overrides
    # -------------------------------------------------------------------------

    def _adi_reopen_historical(self):
        # Private helper called only after reopening a migrated inactive quotation.
        for line in self:
            order = line.adi_sale_order_id
            if (order.adi_historical_review_classification != 'active' or
                    order.state not in ('draft', 'sent') or order.x_studio_lifecycle != 'In progress' or
                    order.adi_review_started or line.adi_approved_at):
                raise UserError(_('Cannot reset historical evidence on this quotation.'))
        return super(SaleApproval, self.sudo()).write({
            'adi_status': 'to_review', 'adi_approved_by_id': False,
            'adi_approved_by_name': False, 'adi_approval_date': False,
            'adi_approval_authority': False, 'adi_comments': False,
        })

    def write(self, vals):
        """
        Permit approval decisions and comments whilst protecting
        approval definitions and signature evidence.

        Completed decisions cannot be changed directly.
        """

        return self._adi_write_decision(vals)

    def _adi_write_decision(self, vals, final_wizard=False):
        allowed_fields = {
            'adi_status',
            'adi_comments',
        }

        if set(vals) - allowed_fields:
            raise AccessError(_(
                "Approval definitions and signature evidence "
                "cannot be modified directly."
            ))

        self.check_access_rights('write')
        self.check_access_rule('write')

        for record in self:

            # Require write access to the associated Sales Order.
            order = record.adi_sale_order_id
            order.check_access_rights('write')
            order.check_access_rule('write')

            if order.state not in ('draft', 'sent') or order._adi_lifecycle_blocks_workflow():
                raise UserError(_("Approvals are locked outside open quotations."))

            if record.adi_gate == 'proposal' and order.adi_final_signed and vals:
                raise UserError(_('Proposal approval evidence is locked after Final Commercial Approval.'))
            was_ready = not order._adi_missing_gate()
            record_vals = dict(vals)

            new_status = record_vals.get(
                'adi_status',
                record.adi_status,
            )

            status_changed = new_status != record.adi_status

            if status_changed:
                if not order.adi_review_started:
                    raise UserError(_("Send for Approval must be completed first."))

                # Completed approvals require controlled reapproval.
                if record.adi_status != 'to_review':
                    raise UserError(_(
                        "A completed approval cannot be changed "
                        "directly."
                    ))

                if new_status not in ('approved', 'not_applicable'):
                    raise UserError(_(
                        "Invalid approval status transition."
                    ))

                if (
                    new_status == 'not_applicable'
                    and not record.adi_allow_not_applicable
                ):
                    raise UserError(_(
                        "Not applicable is not permitted "
                        "for this approval."
                    ))

                if record.adi_gate == 'pov':
                    if not final_wizard:
                        raise UserError(_('Use the Final Commercial Approval wizard.'))
                    order._adi_check_pov()

                authority = record._get_approval_authority()
                approval_date = fields.Date.context_today(record)

                # Capture signature evidence using the current user.
                record_vals.update({
                    'adi_approved_by_id': self.env.uid,
                    'adi_approved_by_name': self.env.user.name,
                    'adi_approval_date': approval_date,
                    'adi_approved_at': fields.Datetime.now(),
                    'adi_first_approved_at': record.adi_first_approved_at or fields.Datetime.now(),
                    'adi_approval_authority': authority,
                    'adi_first_approval_date': (
                        record.adi_first_approval_date
                        or approval_date
                    ),
                })

                if record.adi_gate == 'pov':
                    record_vals.update(adi_signed_amount=order.amount_untaxed,
                                       adi_signed_currency_id=order.currency_id.id,
                                       adi_signed_limit=record._adi_limit())
                    order._adi_record_pov()
                    order._adi_snapshot_register()

            # Use the parent ORM method to write validated values,
            # including protected signature evidence.
            super(SaleApproval, record).write(record_vals)

            if status_changed:
                record._post_approval_note()
                if record.adi_gate == 'pov':
                    order._adi_record_approval_timestamp('pov')
                    self.env['adi.sale.workflow.wizard']._adi_send_internal(order, _('Final Commercial Approval complete'), _('Final Commercial Approval recorded. Review the order for confirmation.'), order.adi_proposal_lead_id, self.env['res.users'].browse(), chatter=False)
                if record.adi_gate == 'proposal' and not was_ready and not order._adi_missing_gate():
                    order._adi_record_approval_timestamp('proposal')
                    order._adi_notify_proposal_ready()

        return True