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

from odoo import api, fields, models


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