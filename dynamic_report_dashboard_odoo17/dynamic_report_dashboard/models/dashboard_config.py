# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import safe_eval

_logger = logging.getLogger(__name__)

SECTION_KINDS = [
    ('generic', 'Generic Report'),
    ('cash_advance', 'Cash Advance'),
    ('retirement', 'Retirement / SOE'),
    ('procurement', 'Procurement'),
    ('store', 'Store / Material'),
    ('leave', 'Leave'),
    ('accounting', 'Accounting'),
]


class DynamicDashboardConfig(models.Model):
    _name = 'dynamic.dashboard.config'
    _description = 'Dynamic Reporting Dashboard'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    description = fields.Char(help="Short subtitle shown on the dashboard header.")
    icon = fields.Char(default='fa-bar-chart',
                       help="Font Awesome 4 icon class, e.g. fa-file-text-o, fa-money, fa-calendar, fa-truck.")
    color = fields.Char(default='#4f46e5', help="Accent colour (hex).")
    group_ids = fields.Many2many('res.groups', 'dynamic_dashboard_config_group_rel', 'config_id', 'group_id',
                                 string='Visible to Groups',
                                 help="Leave empty to show this dashboard to every dashboard user.")

    # ---- source model
    model_id = fields.Many2one('ir.model', string='Model', required=True, ondelete='cascade')
    model_name = fields.Char(related='model_id.model', store=True, readonly=True)
    domain = fields.Char(default='[]', help="Base filter applied to every report of this dashboard.")

    # ---- field mapping
    date_field_id = fields.Many2one('ir.model.fields', string='Date Field', ondelete='set null',
                                    domain="[('model_id', '=', model_id), ('ttype', 'in', ['date', 'datetime'])]")
    state_field_id = fields.Many2one('ir.model.fields', string='Status Field', ondelete='set null',
                                     domain="[('model_id', '=', model_id), ('ttype', 'in', ['selection', 'char'])]")
    department_field_id = fields.Many2one('ir.model.fields', string='Department Field', ondelete='set null',
                                          domain="[('model_id', '=', model_id), ('ttype', '=', 'many2one')]")
    employee_field_id = fields.Many2one('ir.model.fields', string='Employee / Requester Field', ondelete='set null',
                                        domain="[('model_id', '=', model_id), ('ttype', '=', 'many2one')]")
    branch_field_id = fields.Many2one('ir.model.fields', string='Branch Field', ondelete='set null',
                                      domain="[('model_id', '=', model_id), ('ttype', '=', 'many2one')]")
    type_field_id = fields.Many2one('ir.model.fields', string='Type Field', ondelete='set null',
                                    domain="[('model_id', '=', model_id), ('ttype', 'in', ['selection', 'char', 'many2one'])]",
                                    help="Field used to split records by type (e.g. memo_type_key).")

    # ---- amounts
    amount_source = fields.Selection([
        ('none', 'No amounts'),
        ('header', 'Field on the record'),
        ('lines', 'Sum of lines'),
    ], default='none', required=True)
    amount_field_id = fields.Many2one('ir.model.fields', string='Amount Field', ondelete='set null',
                                      domain="[('model_id', '=', model_id), ('ttype', 'in', ['float', 'monetary', 'integer'])]")
    used_field_id = fields.Many2one('ir.model.fields', string='Used / Spent Field', ondelete='set null',
                                    domain="[('model_id', '=', model_id), ('ttype', 'in', ['float', 'monetary', 'integer'])]")
    line_field_id = fields.Many2one('ir.model.fields', string='Lines Field', ondelete='set null',
                                    domain="[('model_id', '=', model_id), ('ttype', 'in', ['one2many', 'many2many'])]")
    line_model = fields.Char(related='line_field_id.relation', readonly=True)
    line_amount_field_id = fields.Many2one('ir.model.fields', string='Line Amount (Sub-total)', ondelete='set null',
                                           domain="[('model', '=', line_model), ('ttype', 'in', ['float', 'monetary', 'integer'])]")
    line_used_field_id = fields.Many2one('ir.model.fields', string='Line Used Amount', ondelete='set null',
                                         domain="[('model', '=', line_model), ('ttype', 'in', ['float', 'monetary', 'integer'])]")
    line_qty_field_id = fields.Many2one('ir.model.fields', string='Line Quantity', ondelete='set null',
                                        domain="[('model', '=', line_model), ('ttype', 'in', ['float', 'integer'])]")
    line_product_field_id = fields.Many2one('ir.model.fields', string='Line Product / Item', ondelete='set null',
                                            domain="[('model', '=', line_model), ('ttype', 'in', ['many2one', 'char'])]")

    # ---- workflow
    approved_states = fields.Char(help="Comma separated technical values counted as approved, e.g. Approve,Approve2,Done")
    done_states = fields.Char(help="Comma separated values counted as completed, e.g. Done")
    refused_states = fields.Char(help="Comma separated values counted as refused/cancelled, e.g. Refuse")
    pending_states = fields.Char(help="Comma separated values counted as awaiting action, e.g. submit,Sent")
    available_states = fields.Text(compute='_compute_available_states', string='Available Status Values')
    approval_tracking = fields.Boolean(
        string='Measure Approval Speed', default=True,
        help="Reads the chatter tracking log of the status field to measure how long approvals take.")

    # ---- display
    list_field_ids = fields.Many2many('ir.model.fields', 'dynamic_dashboard_config_list_field_rel',
                                      'config_id', 'field_id', string='Columns of Recent Records',
                                      domain="[('model_id', '=', model_id)]")
    group_field_ids = fields.Many2many('ir.model.fields', 'dynamic_dashboard_config_group_field_rel',
                                       'config_id', 'field_id', string='Extra Breakdowns',
                                       domain="[('model_id', '=', model_id), ('ttype', 'in', ['many2one', 'selection', 'char', 'boolean'])]",
                                       help="Each field adds a breakdown chart (e.g. journal, partner, payment state).")
    recent_limit = fields.Integer(default=10, string='Recent Records')
    forecast_months = fields.Integer(default=6, string='Months used for Forecast')
    section_ids = fields.One2many('dynamic.dashboard.config.section', 'config_id', string='Sub Reports', copy=True)

    @api.depends('model_id', 'state_field_id')
    def _compute_available_states(self):
        for rec in self:
            text = ''
            if rec.model_name and rec.state_field_id and rec.model_name in self.env:
                info = self.env[rec.model_name].fields_get([rec.state_field_id.name]).get(rec.state_field_id.name, {})
                sel = info.get('selection') or []
                text = '\n'.join('%s  →  %s' % (k, v) for k, v in sel)
            rec.available_states = text

    @api.onchange('model_id')
    def _onchange_model_id(self):
        for f in ('date_field_id', 'state_field_id', 'department_field_id', 'employee_field_id', 'branch_field_id',
                  'type_field_id', 'amount_field_id', 'used_field_id', 'line_field_id'):
            if self[f] and self[f].model_id != self.model_id:
                self[f] = False

    @api.constrains('domain')
    def _check_domain(self):
        for rec in self:
            try:
                dom = safe_eval(rec.domain or '[]')
                if not isinstance(dom, (list, tuple)):
                    raise ValueError()
            except Exception:
                raise ValidationError(_("The base domain of '%s' is not a valid domain.") % rec.name)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _split(value):
        return [v.strip() for v in (value or '').split(',') if v.strip()]

    def _get_base_domain(self):
        self.ensure_one()
        try:
            return list(safe_eval(self.domain or '[]'))
        except Exception:
            return []

    def action_open_dashboard(self):
        action = self.env['ir.actions.actions']._for_xml_id('dynamic_report_dashboard.action_dynamic_dashboard')
        action['params'] = {'config_id': self.id}
        return action

    # ------------------------------------------------------------------ presets
    def _field(self, model, name):
        return self.env['ir.model.fields'].sudo().search([('model', '=', model), ('name', '=', name)], limit=1)

    def _first_field(self, model, names):
        for n in names:
            f = self._field(model, n)
            if f:
                return f
        return self.env['ir.model.fields']

    def _match_states(self, model, field_name, wanted):
        """Return comma list of selection keys matching ``wanted`` (case-insensitive)."""
        if not field_name or model not in self.env:
            return ','.join(wanted)
        sel = self.env[model].fields_get([field_name]).get(field_name, {}).get('selection') or []
        keys = {str(k).lower(): k for k, _v in sel}
        found = [keys[w.lower()] for w in wanted if w.lower() in keys]
        return ','.join(found or wanted)

    @api.model
    def action_load_presets(self):
        created = self._load_presets()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Dashboard presets'),
                'message': _('%s preset dashboard(s) created.') % created if created else
                _('No new preset created (already present or source models not installed).'),
                'type': 'success' if created else 'warning',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    @api.model
    def _load_presets(self):
        created = 0
        IrModel = self.env['ir.model'].sudo()
        Section = self.env['dynamic.dashboard.config.section']

        # ---------------- Request application (memo.model)
        memo = IrModel.search([('model', '=', 'memo.model')], limit=1)
        if memo and not self.search([('model_id', '=', memo.id)], limit=1):
            m = 'memo.model'
            state = self._field(m, 'state')
            line = self._field(m, 'product_ids')
            line_model = line.relation if line else False
            vals = {
                'name': 'Request Applications',
                'description': 'Requests, approvals, expenditure and utilisation',
                'icon': 'fa-file-text-o',
                'color': '#4f46e5',
                'sequence': 1,
                'model_id': memo.id,
                'date_field_id': self._first_field(m, ['date', 'request_date']).id,
                'state_field_id': state.id,
                'department_field_id': self._field(m, 'department_id').id,
                'employee_field_id': self._field(m, 'employee_id').id,
                'branch_field_id': self._field(m, 'branch_id').id,
                'type_field_id': self._field(m, 'memo_type_key').id,
                'amount_source': 'lines' if line else 'none',
                'line_field_id': line.id,
                'approved_states': self._match_states(m, state.name, ['Approve', 'Approve2', 'Done']),
                'done_states': self._match_states(m, state.name, ['Done']),
                'refused_states': self._match_states(m, state.name, ['Refuse']),
                'pending_states': self._match_states(m, state.name, ['submit', 'Sent']),
                'approval_tracking': True,
                'forecast_months': 6,
            }
            if line_model:
                vals.update({
                    'line_amount_field_id': self._field(line_model, 'sub_total_amount').id,
                    'line_used_field_id': self._field(line_model, 'used_amount').id,
                    'line_qty_field_id': self._field(line_model, 'quantity_available').id,
                    'line_product_field_id': self._first_field(line_model, ['product_id', 'name', 'description']).id,
                })
            list_fields = [self._field(m, n) for n in ('code', 'date', 'employee_id', 'department_id',
                                                      'memo_type_key', 'state')]
            vals['list_field_ids'] = [(6, 0, [f.id for f in list_fields if f])]
            br = self._field(m, 'branch_id')
            vals['group_field_ids'] = [(6, 0, [br.id] if br else [])]
            cfg = self.create(vals)
            leave_days = self._first_field(m, ['leave_days', 'number_of_days', 'no_of_days', 'days', 'duration'])
            po = self._field(m, 'po_ids')
            for seq, (name, key, kind, icon, color) in enumerate([
                ('Store Requests', 'material_request', 'store', 'fa-cubes', '#0891b2'),
                ('Cash Advance', 'cash_advance', 'cash_advance', 'fa-money', '#16a34a'),
                ('Retirements (SOE)', 'soe', 'retirement', 'fa-exchange', '#ca8a04'),
                ('Procurement', 'procurement_request', 'procurement', 'fa-shopping-cart', '#db2777'),
                ('Leave Requests', 'leave_request', 'leave', 'fa-calendar', '#7c3aed'),
            ]):
                Section.create({
                    'config_id': cfg.id,
                    'sequence': seq,
                    'name': name,
                    'kind': kind,
                    'icon': icon,
                    'color': color,
                    'domain': "[('memo_type_key', '=', '%s')]" % key,
                    'leave_days_field_id': leave_days.id if kind == 'leave' else False,
                    'po_field_id': po.id if kind == 'procurement' and po else False,
                })
            created += 1

        # ---------------- Accounting (account.move)
        move = IrModel.search([('model', '=', 'account.move')], limit=1)
        if move and not self.search([('model_id', '=', move.id)], limit=1):
            m = 'account.move'
            cfg = self.create({
                'name': 'Accounting',
                'description': 'Posted entries, invoices, bills and refunds',
                'icon': 'fa-university',
                'color': '#0f766e',
                'sequence': 50,
                'model_id': move.id,
                'date_field_id': self._field(m, 'date').id,
                'state_field_id': self._field(m, 'state').id,
                'employee_field_id': self._field(m, 'partner_id').id,
                'type_field_id': self._field(m, 'move_type').id,
                'amount_source': 'header',
                'amount_field_id': self._field(m, 'amount_total').id,
                'approved_states': 'posted',
                'done_states': 'posted',
                'refused_states': 'cancel',
                'pending_states': 'draft',
                'approval_tracking': True,
                'list_field_ids': [(6, 0, [f.id for f in (self._field(m, n) for n in (
                    'name', 'date', 'partner_id', 'journal_id', 'move_type', 'amount_total', 'state')) if f])],
                'group_field_ids': [(6, 0, [f.id for f in (self._field(m, n) for n in (
                    'journal_id', 'payment_state')) if f])],
            })
            for seq, (name, dom, icon, color) in enumerate([
                ('Confirmed Entries', "[('state', '=', 'posted')]", 'fa-check-square-o', '#0f766e'),
                ('Customer Invoices', "[('move_type', '=', 'out_invoice')]", 'fa-file-text', '#2563eb'),
                ('Vendor Bills', "[('move_type', '=', 'in_invoice')]", 'fa-file-o', '#ea580c'),
                ('Refunds', "[('move_type', 'in', ['out_refund', 'in_refund'])]", 'fa-undo', '#dc2626'),
                ('Refunded Expenses', "[('move_type', '=', 'in_refund')]", 'fa-reply', '#9333ea'),
            ]):
                Section.create({'config_id': cfg.id, 'sequence': seq, 'name': name, 'kind': 'accounting',
                                'icon': icon, 'color': color, 'domain': dom})
            created += 1
        return created


class DynamicDashboardConfigSection(models.Model):
    _name = 'dynamic.dashboard.config.section'
    _description = 'Dynamic Dashboard Sub Report'
    _order = 'sequence, id'

    config_id = fields.Many2one('dynamic.dashboard.config', required=True, ondelete='cascade')
    model_id = fields.Many2one(related='config_id.model_id', readonly=True)
    model_name = fields.Char(related='config_id.model_name', readonly=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True, translate=True)
    kind = fields.Selection(SECTION_KINDS, default='generic', required=True,
                            help="Adds the report widgets specific to this kind of request.")
    icon = fields.Char(default='fa-circle-o')
    color = fields.Char()
    domain = fields.Char(default='[]', help="Extra filter for this sub report, e.g. [('memo_type_key','=','cash_advance')]")
    leave_days_field_id = fields.Many2one('ir.model.fields', string='Leave Days Field', ondelete='set null',
                                          domain="[('model_id', '=', model_id), ('ttype', 'in', ['float', 'integer'])]")
    po_field_id = fields.Many2one('ir.model.fields', string='Purchase Orders Field', ondelete='set null',
                                  domain="[('model_id', '=', model_id), ('ttype', 'in', ['one2many', 'many2many', 'many2one'])]")

    @api.constrains('domain')
    def _check_domain(self):
        for rec in self:
            try:
                dom = safe_eval(rec.domain or '[]')
                if not isinstance(dom, (list, tuple)):
                    raise ValueError()
            except Exception:
                raise ValidationError(_("The domain of sub report '%s' is not valid.") % rec.name)

    def _get_domain(self):
        self.ensure_one()
        try:
            return list(safe_eval(self.domain or '[]'))
        except Exception:
            return []
