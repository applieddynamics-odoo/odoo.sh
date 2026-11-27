from odoo import _, fields, models
from odoo.exceptions import UserError


class SaleApprovalType(models.Model):
    _name = 'adi.sale.approval.type'
    _description = 'ADI Sales Approval Type'
    _order = 'adi_sequence, id'
    _rec_name = 'adi_name'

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

    _sql_constraints = [
        (
            'adi_approval_code_unique',
            'unique(adi_code)',
            'The approval technical code must be unique.',
        ),
    ]

    # -------------------------------------------------------------------------
    # Configuration protection
    # -------------------------------------------------------------------------

    def write(self, vals):
        """Allow changes to authorised signatories only."""

        allowed_fields = {'adi_authorised_user_ids'}

        if set(vals) - allowed_fields:
            raise UserError(_(
                "Only authorised signatories may be modified. "
                "Approval definitions are maintained through "
                "the ADI Sales custom module."
            ))

        return super().write(vals)    