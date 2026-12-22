from odoo import fields, models


class PovAction(models.Model):
    _name = 'adi.sale.pov.action'
    _description = 'POV action register'
    _order = 'id'

    adi_sale_order_id = fields.Many2one('sale.order', required=True, ondelete='cascade', index=True)
    adi_activity_id = fields.Many2one('mail.activity', ondelete='set null', index=True)
    adi_area = fields.Char()
    adi_summary = fields.Char(required=True)
    adi_details = fields.Html()
    adi_owner_id = fields.Many2one('res.users')
    adi_raised_by_id = fields.Many2one('res.users')
    adi_raised_date = fields.Datetime()
    adi_due_date = fields.Date()
    adi_status = fields.Selection([('open','Open'),('closed','Closed'),('cancelled','Cancelled')], default='open', required=True)
    adi_closed_by_id = fields.Many2one('res.users')
    adi_closed_date = fields.Datetime()
    adi_completion_notes = fields.Html()
    adi_status_at_approval = fields.Selection([('open','Open'),('closed','Closed'),('cancelled','Cancelled')])
    _sql_constraints = [('activity_unique','unique(adi_activity_id)','An activity can only have one POV register entry.')]
