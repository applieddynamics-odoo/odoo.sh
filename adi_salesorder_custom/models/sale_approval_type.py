# -----------------------------------------------------------------------------
# ADI Sales Approval Authorities
# -----------------------------------------------------------------------------
# Purpose:
#   Maintain departmental and executive contract review approval authorities.
#
# Design principles:
#   - Maintain centrally defined approval requirements.
#   - Separate departmental and executive approval authority.
#   - Restrict executive nominations to Settings Administrators.
# -----------------------------------------------------------------------------

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class SaleApprovalType(models.Model):
    """Maintain contract review approval and authority definitions."""

    _name = 'adi.sale.approval.type'
    _description = 'ADI Sales Approval Type'
    _order = 'adi_sequence, id'
    _rec_name = 'adi_name'

    # -------------------------------------------------------------------------
    # Authority definitions
    # -------------------------------------------------------------------------

    adi_name = fields.Char(
        string='Approval',
        required=True,
    )

    adi_code = fields.Char(
        string='Technical Code',
        required=True,
        copy=False,
    )

    adi_gate = fields.Selection(
        selection=[
            ('proposal', 'Approval to Send'),
            ('pov', 'Final Commercial Approval'),
            ('executive', 'Executive Authority'),
        ],
        string='Approval Gate',
        required=True,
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

    adi_authorised_user_ids = fields.Many2many(
        comodel_name='res.users',
        relation='adi_sale_approval_type_user_rel',
        column1='approval_type_id',
        column2='user_id',
        string='Authorised Signatories',
        domain=[
            ('active', '=', True),
            ('share', '=', False),
        ],
    )

    # -------------------------------------------------------------------------
    # Data integrity
    # -------------------------------------------------------------------------

    adi_usd_limit = fields.Float(string="USD limit", default=250000)
    adi_gbp_limit = fields.Float(string="GBP limit", default=150000)

    _sql_constraints = [
        (
            'adi_approval_code_unique',
            'unique(adi_code)',
            'The approval technical code must be unique.',
        ),
    ]

    @api.constrains('adi_authorised_user_ids', 'adi_gate')
    def _check_authorised_users(self):
        """Validate departmental and executive nominations."""

        for record in self:
            users = record.adi_authorised_user_ids.with_context(
                active_test=False
            )

            if record.adi_gate == 'executive':
                if len(users) > 1:
                    raise ValidationError(_(
                        "Only one authorised user may be assigned "
                        "to each executive role."
                    ))

            if any(not user.active or user.share for user in users):
                raise ValidationError(_(
                    "Authorised signatories must be active "
                    "internal users."
                ))

    # -------------------------------------------------------------------------
    # ORM overrides
    # -------------------------------------------------------------------------

    def write(self, vals):
        """Protect authority definitions and executive nominations."""

        allowed_fields = {'adi_authorised_user_ids', 'adi_usd_limit', 'adi_gbp_limit'}
        if {'adi_usd_limit', 'adi_gbp_limit'}.intersection(vals):
            if not self.env.user.has_group('base.group_system') or any(r.adi_gate != 'pov' for r in self):
                raise AccessError(_('Only Settings administrators may change final approval limits.'))
            if any(vals.get(k, 0) < 0 for k in ('adi_usd_limit', 'adi_gbp_limit')):
                raise ValidationError(_('Approval limits cannot be negative.'))

        if set(vals) - allowed_fields:
            raise UserError(_(
                "Only authorised signatories may be modified. "
                "Approval definitions are maintained through "
                "the ADI Sales custom module."
            ))

        # Executive nominations require Settings Administrator rights,
        # independently of standard Sales Administrator permissions.
        if any(record.adi_gate == 'executive' for record in self):
            if not self.env.user.has_group('base.group_system'):
                raise AccessError(_(
                    "Only Settings Administrators may modify "
                    "Executive Authorities."
                ))

        return super().write(vals)