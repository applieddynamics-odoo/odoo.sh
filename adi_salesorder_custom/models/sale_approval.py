from odoo import fields, models


class SaleApproval(models.Model):
    _name = 'adi.sale.approval'
    _description = 'ADI Sales Approval'
    _order = 'adi_sequence, id'
    _rec_name = 'adi_approval_type_id'

    # ---------------------------------------------------------
    # Sales Order relationship
    # ---------------------------------------------------------

    adi_sale_order_id = fields.Many2one(
        comodel_name='sale.order',
        string='Sales Order',
        required=True,
        ondelete='cascade',
        index=True,
        copy=False,
    )

    # ---------------------------------------------------------
    # Approval definition
    # ---------------------------------------------------------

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

    # ---------------------------------------------------------
    # Approval decision
    # ---------------------------------------------------------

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

    # ---------------------------------------------------------
    # Approval evidence
    # ---------------------------------------------------------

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

    adi_comments = fields.Text(
        string='Comments',
        copy=False,
    )

    # ---------------------------------------------------------
    # Database constraints
    # ---------------------------------------------------------

    _sql_constraints = [
        (
            'adi_order_approval_type_unique',
            'unique(adi_sale_order_id, adi_approval_type_id)',
            'Each approval type can only occur once per Sales Order.',
        ),
    ]