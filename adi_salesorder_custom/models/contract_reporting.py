from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    adi_acceptance_data_status = fields.Selection([
        ('not_confirmed', 'Not confirmed'), ('missing', 'Missing PO receipt date'),
        ('invalid', 'Invalid date sequence'), ('valid', 'Valid'),
    ], string='Acceptance data status', compute='_compute_adi_acceptance_data', store=True)
    adi_acceptance_days = fields.Integer(string='Contract acceptance days',
        compute='_compute_adi_acceptance_data', store=True, group_operator='avg')
    adi_acceptance_valid_count = fields.Integer(string='Valid acceptance records',
        compute='_compute_adi_acceptance_data', store=True, group_operator='sum')
    adi_compliance_reporting = fields.Selection([
        ('not_confirmed', 'Not confirmed'), ('unassessed', 'No confirmation evidence'),
        ('compliant', 'Compliant'),
    ], string='Confirmation evidence status', compute='_compute_adi_compliance_reporting', store=True)

    @api.depends('state', 'date_order', 'adi_customer_po_received_date')
    def _compute_adi_acceptance_data(self):
        for order in self:
            status, days = 'not_confirmed', 0
            if order.state == 'sale':
                if not order.adi_customer_po_received_date or not order.date_order:
                    status = 'missing'
                else:
                    delta = (fields.Date.to_date(order.date_order) - order.adi_customer_po_received_date).days
                    status = 'valid' if delta >= 0 else 'invalid'
                    days = delta if delta >= 0 else 0
            order.adi_acceptance_data_status = status
            order.adi_acceptance_days = days
            order.adi_acceptance_valid_count = int(status == 'valid')

    @api.depends('state', 'adi_confirmed_at', 'adi_compliance_at_confirmation')
    def _compute_adi_compliance_reporting(self):
        for order in self:
            order.adi_compliance_reporting = ('not_confirmed' if order.state != 'sale' else
                'compliant' if order.adi_confirmed_at and order.adi_compliance_at_confirmation == 'compliant'
                else 'unassessed')
