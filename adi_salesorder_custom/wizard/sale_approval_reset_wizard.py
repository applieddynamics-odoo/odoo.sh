# -----------------------------------------------------------------------------
# ADI Sales Approval Reset Wizard
# -----------------------------------------------------------------------------
# Purpose:
#   Require a justification before resetting a completed approval.
#
# Design principles:
#   - Keep business logic within the approval model.
#   - Validate reset authority again on confirmation.
#   - Preserve approval evidence in internal chatter.
# -----------------------------------------------------------------------------

from odoo import _, fields, models
from odoo.exceptions import UserError


class SaleApprovalResetWizard(models.TransientModel):
    """Collect the justification for resetting an approval."""

    _name = 'adi.sale.approval.reset.wizard'
    _description = 'ADI Sales Approval Reset Wizard'

    adi_approval_id = fields.Many2one(
        comodel_name='adi.sale.approval',
        string='Approval',
        required=True,
        readonly=True,
        ondelete='cascade',
    )

    adi_reason = fields.Text(
        string='Reason for Reset',
        required=True,
    )

    def action_confirm_reset(self):
        """Validate the justification and reset the selected approval."""

        self.ensure_one()

        reason = (self.adi_reason or '').strip()

        if not reason:
            raise UserError(_(
                "Please provide a reason for resetting this approval."
            ))

        self.adi_approval_id._reset_approval(reason)

        return {
            'type': 'ir.actions.act_window_close',
        }