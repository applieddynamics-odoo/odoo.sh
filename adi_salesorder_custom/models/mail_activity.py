from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    adi_review_type_id = fields.Many2one('adi.sale.approval.type', readonly=True, copy=False, ondelete='restrict')

    adi_requested_reviewer_ids = fields.Many2many('res.users', 'adi_activity_reviewer_rel', 'activity_id', 'user_id', readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        result = super().create(vals_list)
        pov_type = self.env.ref("adi_salesorder_custom.activity_type_pov", raise_if_not_found=False)
        for activity in result.filtered(lambda a: pov_type and a.activity_type_id == pov_type and a.res_model == "sale.order"):
            order = self.env["sale.order"].browse(activity.res_id)
            if order.adi_pov_completed or not order.adi_pov_started or order.state != "sent":
                raise UserError(_("POV actions can only be created during verification."))
        return result

    def _adi_check_revalidation_authority(self):
        activity_type = self.env.ref('adi_salesorder_custom.activity_type_revalidation', raise_if_not_found=False)
        if not activity_type:
            return
        user = self.env.user
        executives = self.env['adi.sale.approval.type'].sudo().search([
            ('adi_code', 'in', ['ceo', 'coo'])]).mapped('adi_authorised_user_ids')
        for activity in self.sudo().filtered(lambda a: a.activity_type_id == activity_type):
            if not user.active or user.share or user not in (executives | activity.adi_review_type_id.adi_authorised_user_ids):
                raise AccessError(_('Only an authorised reviewer for this discipline or an executive may close or change this revalidation activity.'))

    def _action_done(self, *args, **kwargs):
        self._adi_check_revalidation_authority()
        activity_type = self.env.ref('adi_salesorder_custom.activity_type_revalidation')
        pending = [(self.env['sale.order'].browse(a.res_id), a.summary, a.adi_requested_reviewer_ids) for a in self.filtered(lambda a: a.activity_type_id == activity_type and a.res_model == 'sale.order')]
        result = super()._action_done(*args, **kwargs)
        for order, summary, reviewers in pending:
            self.env['adi.sale.workflow.wizard']._adi_send_internal(order, _('Revalidation complete'), _('%s completed by %s.') % (summary, self.env.user.name), order.adi_proposal_lead_id, reviewers)
        return result

    def unlink(self):
        self._adi_check_revalidation_authority()
        return super().unlink()

    def write(self, vals):
        if {'adi_review_type_id', 'adi_requested_reviewer_ids'}.intersection(vals):
            raise AccessError(_('The revalidation discipline cannot be changed.'))
        self._adi_check_revalidation_authority()
        pov_type = self.env.ref('adi_salesorder_custom.activity_type_pov', raise_if_not_found=False)
        previous = {a.id: a.user_id for a in self if pov_type and a.activity_type_id == pov_type and a.res_model == 'sale.order'} if 'user_id' in vals else {}
        result = super().write(vals)
        for a in self:
            if a.id in previous and previous[a.id] != a.user_id:
                order = self.env['sale.order'].browse(a.res_id)
                self.env['adi.sale.workflow.wizard']._adi_send_internal(order, _('POV action reassigned'), _('%s. Due: %s') % (a.summary, a.date_deadline.strftime('%d %b %Y')), a.user_id, self.env['res.users'].browse())
        return result
