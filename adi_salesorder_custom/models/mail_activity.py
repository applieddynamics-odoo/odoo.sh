from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    adi_review_type_id = fields.Many2one('adi.sale.approval.type', readonly=True, copy=False, ondelete='restrict')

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
        return super()._action_done(*args, **kwargs)

    def unlink(self):
        self._adi_check_revalidation_authority()
        return super().unlink()

    def write(self, vals):
        if 'adi_review_type_id' in vals:
            raise AccessError(_('The revalidation discipline cannot be changed.'))
        self._adi_check_revalidation_authority()
        return super().write(vals)
