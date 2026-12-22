from odoo import _, fields, models
from odoo.exceptions import AccessError


class MailMessage(models.Model):
    _inherit = 'mail.message'

    adi_contract_evidence = fields.Boolean(copy=False, readonly=True)

    def _get_message_format_fields(self):
        return super()._get_message_format_fields() + ['adi_contract_evidence']

    def write(self, vals):
        protected = {'body', 'subject', 'model', 'res_id', 'author_id',
                     'date', 'message_type', 'subtype_id', 'adi_contract_evidence'}
        if (not self.env.su and 'adi_contract_evidence' in vals) or (protected.intersection(vals) and self.sudo().filtered('adi_contract_evidence')):
            raise AccessError(_('Formal contract review evidence cannot be edited.'))
        return super().write(vals)

    def unlink(self):
        if self.sudo().filtered('adi_contract_evidence'):
            raise AccessError(_('Formal contract review evidence cannot be deleted.'))
        return super().unlink()
