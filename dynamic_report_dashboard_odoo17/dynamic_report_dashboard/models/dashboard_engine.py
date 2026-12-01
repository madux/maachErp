# -*- coding: utf-8 -*-
"""Aggregation engine of the dynamic reporting dashboard.

Every report is returned as a generic payload so that the web client can render
any configured model without model specific code:

    {
        'title', 'subtitle', 'color', 'icon', 'model', 'base_domain',
        'cards':   [{key, label, value, fmt, icon, color, sub, delta, domain}],
        'charts':  [{key, title, type, size, fmt, labels, datasets: [{label, data, axis, dashed, kind}]}],
        'tables':  [{key, title, size, columns: [{key, label, fmt}], rows: [{..., _domain}]}],
        'insights':[{icon, color, text}],
        'recent':  {columns, rows},
    }
"""
import logging
from collections import OrderedDict, defaultdict
from datetime import date, datetime, timedelta

from markupsafe import escape

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)

BATCH = 1000
NOT_SET = 'Not set'
WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
APPROVAL_BUCKETS = [(4, '< 4 h'), (24, '4 – 24 h'), (72, '1 – 3 days'), (168, '3 – 7 days'), (None, '> 7 days')]
AGING_BUCKETS = [(2, '0 – 2 days'), (7, '3 – 7 days'), (14, '8 – 14 days'), (30, '15 – 30 days'), (None, '> 30 days')]


# ---------------------------------------------------------------------- utils
def _chunks(lst, n=BATCH):
    for i in range(0, len(lst), n):
        yield lst[i:i + n]


def _to_date(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return fields.Date.to_date(str(value)[:10])
    except Exception:
        return None


def _to_dt(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return fields.Datetime.to_datetime(value)
    except Exception:
        return None


def _pct(part, whole):
    return round(part * 100.0 / whole, 1) if whole else 0.0


def _round(value, digits=2):
    return round(value or 0.0, digits)


def _delta(current, previous):
    if previous is None:
        return None
    if not previous:
        return 100.0 if current else 0.0
    return round((current - previous) * 100.0 / abs(previous), 1)


def _linreg_forecast(values, steps=1):
    """Least squares forecast of the next ``steps`` values."""
    n = len(values)
    if not n:
        return [0.0] * steps
    if n == 1:
        return [max(values[0], 0.0)] * steps
    mean_x = (n - 1) / 2.0
    mean_y = sum(values) / float(n)
    den = sum((x - mean_x) ** 2 for x in range(n))
    slope = sum((x - mean_x) * (y - mean_y) for x, y in enumerate(values)) / den if den else 0.0
    intercept = mean_y - slope * mean_x
    return [max(intercept + slope * (n + k), 0.0) for k in range(steps)]


def _month_key(d):
    return '%04d-%02d' % (d.year, d.month)


def _month_label(key):
    y, m = key.split('-')
    return '%s %s' % (MONTHS[int(m) - 1], y[2:])


def _shift_month(d, delta):
    m = d.month - 1 + delta
    return date(d.year + m // 12, m % 12 + 1, 1)


def _m2o(value):
    if isinstance(value, (list, tuple)) and value:
        return value[0], value[1]
    return False, NOT_SET


def _e(value):
    return str(escape(value if value not in (None, False) else NOT_SET))


def _bucket(value, buckets):
    for limit, label in buckets:
        if limit is None or value <= limit:
            return label
    return buckets[-1][1]


class DynamicDashboardEngine(models.AbstractModel):
    _name = 'dynamic.dashboard.engine'
    _description = 'Dynamic Dashboard Engine'

    # ================================================================== API
    @api.model
    def get_menu(self):
        user_groups = self.env.user.groups_id
        configs = []
        for cfg in self.env['dynamic.dashboard.config'].search([]):
            if cfg.group_ids and not (cfg.group_ids & user_groups):
                continue
            if not cfg.model_name or cfg.model_name not in self.env:
                continue
            if not self.env[cfg.model_name].check_access_rights('read', raise_exception=False):
                continue
            color = cfg.color or '#4f46e5'
            configs.append({
                'id': cfg.id,
                'name': cfg.name,
                'icon': cfg.icon or 'fa-bar-chart',
                'color': color,
                'description': cfg.description or '',
                'model': cfg.model_name,
                'sections': [{
                    'id': s.id, 'name': s.name, 'kind': s.kind,
                    'icon': s.icon or 'fa-circle-o', 'color': s.color or color,
                } for s in cfg.section_ids],
            })
        company = self.env.company
        currency = company.currency_id
        return {
            'configs': configs,
            'company': company.name,
            'currency': {'symbol': currency.symbol or '', 'position': currency.position or 'before',
                         'decimals': currency.decimal_places},
            'is_manager': self.env.user.has_group('dynamic_report_dashboard.group_dashboard_manager'),
        }

    @api.model
    def get_dashboard_data(self, config_id, filters=None, section_id=False):
        filters = filters or {}
        cfg = self.env['dynamic.dashboard.config'].browse(int(config_id)).exists()
        if not cfg:
            raise UserError(_('This dashboard no longer exists.'))
        if cfg.group_ids and not (cfg.group_ids & self.env.user.groups_id):
            raise AccessError(_('You are not allowed to view this dashboard.'))
        if cfg.model_name not in self.env:
            raise UserError(_('The model %s is not installed.') % cfg.model_name)
        section = self.env['dynamic.dashboard.config.section']
        if section_id:
            section = section.browse(int(section_id)).exists().filtered(lambda s: s.config_id == cfg)
        c = self._make_context(cfg, section, filters)
        recs = self._fetch(c, c['domain'])
        prev = self._fetch(c, c['prev_domain']) if c['prev_domain'] is not None else None
        approval = self._approval_stats(c, recs)
        if section:
            data = self._build_section(c, recs, prev, approval)
        else:
            data = self._build_overview(c, recs, prev, approval)
        data['charts'] = [ch for ch in data['charts'] if ch.get('labels')]
        data['tables'] = [t for t in data['tables'] if t.get('rows')]
        data.update(self._header(c, len(recs)))
        return data

    # ================================================================ context
    @api.model
    def _make_context(self, cfg, section, filters):
        Model = self.env[cfg.model_name]

        def fname(field):
            return field.name if field and field.name in Model._fields else False

        c = {
            'cfg': cfg, 'section': section, 'Model': Model, 'model': cfg.model_name,
            'date': fname(cfg.date_field_id), 'state': fname(cfg.state_field_id),
            'dept': fname(cfg.department_field_id), 'emp': fname(cfg.employee_field_id),
            'branch': fname(cfg.branch_field_id), 'type': fname(cfg.type_field_id),
            'amount': False, 'used': False, 'lines': False,
            'has_amount': cfg.amount_source != 'none',
        }
        if cfg.amount_source == 'header':
            c['amount'] = fname(cfg.amount_field_id)
            c['used'] = fname(cfg.used_field_id)
            c['has_amount'] = bool(c['amount'])
        elif cfg.amount_source == 'lines' and fname(cfg.line_field_id):
            c['lines'] = cfg.line_field_id.name
            c['has_amount'] = bool(cfg.line_amount_field_id)
        else:
            c['has_amount'] = False
        c['has_used'] = bool(c['used'] or (c['lines'] and cfg.line_used_field_id))
        c['has_qty'] = bool(c['lines'] and cfg.line_qty_field_id)

        c['state_labels'] = self._selection_map(Model, c['state'])
        c['type_labels'] = self._selection_map(Model, c['type'])
        split = cfg._split
        c['done_keys'] = set(split(cfg.done_states))
        c['approved_keys'] = set(split(cfg.approved_states)) | c['done_keys']
        c['refused_keys'] = set(split(cfg.refused_states))
        c['pending_keys'] = set(split(cfg.pending_states))

        date_ttype = cfg.date_field_id.ttype if c['date'] else 'datetime'
        date_field = c['date'] or 'create_date'
        d_from = _to_date(filters.get('date_from'))
        d_to = _to_date(filters.get('date_to'))
        base = cfg._get_base_domain()
        if section:
            base += section._get_domain()
        extra = []
        if filters.get('branch_id') and c['branch']:
            extra.append((c['branch'], '=', int(filters['branch_id'])))
        dept_dom = []
        if filters.get('department_id') and c['dept']:
            dept_dom = [(c['dept'], '=', int(filters['department_id']))]
        date_dom = self._date_domain(date_field, date_ttype, d_from, d_to)
        c['domain'] = base + date_dom + extra + dept_dom
        c['domain_options'] = base + date_dom
        c['prev_domain'] = None
        if d_from and d_to and d_to >= d_from:
            span = (d_to - d_from).days + 1
            p_to = d_from - timedelta(days=1)
            p_from = p_to - timedelta(days=span - 1)
            c['prev_domain'] = base + self._date_domain(date_field, date_ttype, p_from, p_to) + extra + dept_dom
        c['date_from'], c['date_to'] = d_from, d_to
        c['ref_date'] = min(d_to or fields.Date.context_today(self), fields.Date.context_today(self))
        return c

    @api.model
    def _date_domain(self, fname, ttype, d_from, d_to):
        dom = []
        if d_from:
            dom.append((fname, '>=', fields.Date.to_string(d_from) if ttype == 'date'
                        else fields.Date.to_string(d_from) + ' 00:00:00'))
        if d_to:
            dom.append((fname, '<=', fields.Date.to_string(d_to) if ttype == 'date'
                        else fields.Date.to_string(d_to) + ' 23:59:59'))
        return dom

    @api.model
    def _selection_map(self, Model, fname):
        if not fname:
            return {}
        info = Model.fields_get([fname]).get(fname, {})
        return {k: v for k, v in (info.get('selection') or [])}

    # ================================================================== fetch
    @api.model
    def _fetch(self, c, domain):
        cfg, Model = c['cfg'], c['Model']
        wanted = {'id', 'create_date', 'display_name'}
        for key in ('date', 'state', 'dept', 'emp', 'branch', 'type', 'amount', 'used', 'lines'):
            if c.get(key):
                wanted.add(c[key])
        wanted |= {f.name for f in cfg.group_field_ids if f.name in Model._fields}
        section = c['section']
        if section:
            if section.leave_days_field_id and section.leave_days_field_id.name in Model._fields:
                wanted.add(section.leave_days_field_id.name)
            if section.po_field_id and section.po_field_id.name in Model._fields:
                wanted.add(section.po_field_id.name)
        order = '%s desc, id desc' % c['date'] if c['date'] else 'id desc'
        recs = Model.search_read(domain, list(wanted), order=order)

        for r in recs:
            r['_date'] = _to_date(r.get(c['date'])) if c['date'] else _to_date(r.get('create_date'))
            r['_state'] = r.get(c['state']) if c['state'] else False
            r['_amount'] = float(r.get(c['amount']) or 0.0) if c['amount'] else 0.0
            r['_used'] = float(r.get(c['used']) or 0.0) if c['used'] else 0.0
            r['_qty'] = 0.0
            r['_items'] = []
        if c['lines'] and recs:
            self._attach_lines(c, recs)
        return recs

    @api.model
    def _attach_lines(self, c, recs):
        cfg = c['cfg']
        Line = self.env[c['Model']._fields[c['lines']].comodel_name].sudo()
        amt = cfg.line_amount_field_id.name if cfg.line_amount_field_id.name in Line._fields else False
        used = cfg.line_used_field_id.name if cfg.line_used_field_id.name in Line._fields else False
        qty = cfg.line_qty_field_id.name if cfg.line_qty_field_id.name in Line._fields else False
        prod = cfg.line_product_field_id.name if cfg.line_product_field_id.name in Line._fields else False
        line_parent = {}
        for r in recs:
            for lid in r.get(c['lines']) or []:
                line_parent[lid] = r
        read_fields = [f for f in (amt, used, qty, prod) if f]
        if not line_parent or not read_fields:
            return
        for chunk in _chunks(list(line_parent)):
            for line in Line.browse(chunk).read(read_fields):
                r = line_parent[line['id']]
                a = float(line.get(amt) or 0.0) if amt else 0.0
                q = float(line.get(qty) or 0.0) if qty else 0.0
                r['_amount'] += a
                r['_used'] += float(line.get(used) or 0.0) if used else 0.0
                r['_qty'] += q
                if prod:
                    pv = line.get(prod)
                    pkey, pname = _m2o(pv) if isinstance(pv, (list, tuple)) or not pv else (pv, pv)
                    r['_items'].append((pkey, pname, q, a))

    # =========================================================== classifiers
    def _approved(self, c, recs):
        return [r for r in recs if r['_state'] in c['approved_keys']]

    def _refused(self, c, recs):
        return [r for r in recs if r['_state'] in c['refused_keys']]

    def _pending(self, c, recs):
        return [r for r in recs if r['_state'] in c['pending_keys']]

    def _dom(self, c, extra=None):
        return list(c['domain']) + list(extra or [])

    def _state_dom(self, c, keys):
        return self._dom(c, [(c['state'], 'in', list(keys))]) if c['state'] and keys else False

    # ============================================================== approval
    @api.model
    def _approval_stats(self, c, recs):
        res = {'enabled': False, 'by_rec': {}, 'approvers': {}, 'first': [], 'approve': []}
        cfg = c['cfg']
        if not (cfg.approval_tracking and c['state'] and recs) or 'mail.tracking.value' not in self.env:
            return res
        Tracking = self.env['mail.tracking.value'].sudo()
        tfield = 'field_id' if 'field_id' in Tracking._fields else 'field'
        approved_vals = set()
        for key in c['approved_keys']:
            approved_vals.add(str(key))
            approved_vals.add(str(c['state_labels'].get(key, key)))
        rec_map = {r['id']: r for r in recs}
        events = defaultdict(list)
        try:
            for chunk in _chunks(list(rec_map)):
                tvals = Tracking.search_read([
                    (tfield, '=', cfg.state_field_id.id),
                    ('mail_message_id.model', '=', c['model']),
                    ('mail_message_id.res_id', 'in', chunk),
                ], ['mail_message_id', 'new_value_char'])
                msg_ids = list({t['mail_message_id'][0] for t in tvals if t['mail_message_id']})
                msgs = {m['id']: m for m in self.env['mail.message'].sudo().browse(msg_ids).read(
                    ['res_id', 'date', 'author_id'])}
                for t in tvals:
                    msg = msgs.get(t['mail_message_id'] and t['mail_message_id'][0])
                    if msg and msg['res_id'] in rec_map:
                        events[msg['res_id']].append((_to_dt(msg['date']), t['new_value_char'] or '',
                                                      _m2o(msg['author_id'])[1]))
        except Exception as e:  # tracking schema differs on exotic setups: never break the dashboard
            _logger.warning('Dynamic dashboard: approval tracking unavailable (%s)', e)
            return res
        res['enabled'] = True
        approvers = defaultdict(lambda: {'count': 0, 'hours': 0.0})
        for rid, evs in events.items():
            created = _to_dt(rec_map[rid].get('create_date'))
            if not created:
                continue
            evs.sort(key=lambda e: e[0] or created)
            info = {}
            first = evs[0]
            if first[0]:
                info['first'] = max((first[0] - created).total_seconds() / 3600.0, 0.0)
                res['first'].append(info['first'])
            for ev_date, new_val, author in evs:
                if new_val in approved_vals and ev_date:
                    info['approve'] = max((ev_date - created).total_seconds() / 3600.0, 0.0)
                    info['approver'] = author
                    res['approve'].append(info['approve'])
                    approvers[author]['count'] += 1
                    approvers[author]['hours'] += info['approve']
                    break
            res['by_rec'][rid] = info
        res['approvers'] = approvers
        return res

    @staticmethod
    def _avg(values):
        return round(sum(values) / len(values), 1) if values else 0.0

    # ============================================================== builders
    def _header(self, c, count):
        cfg, section = c['cfg'], c['section']
        dept_opts, branch_opts = [], []
        Model = c['Model']
        for key, target in (('dept', dept_opts), ('branch', branch_opts)):
            fname = c[key]
            if fname and Model._fields[fname].store:
                try:
                    groups = Model.read_group(c['domain_options'], [fname], [fname], lazy=False)
                    for g in groups:
                        if g.get(fname):
                            target.append({'id': g[fname][0], 'name': str(g[fname][1])})
                except Exception:
                    pass
        target_sort = lambda lst: sorted(lst, key=lambda x: x['name'].lower())
        return {
            'title': section.name if section else cfg.name,
            'subtitle': (cfg.name if section else cfg.description) or '',
            'icon': (section.icon if section else cfg.icon) or 'fa-bar-chart',
            'color': (section.color if section else None) or cfg.color or '#4f46e5',
            'model': c['model'],
            'base_domain': c['domain'],
            'record_count': count,
            'kind': section.kind if section else 'overview',
            'filters': {
                'departments': target_sort(dept_opts),
                'branches': target_sort(branch_opts),
                'has_department': bool(c['dept']),
                'has_branch': bool(c['branch']),
            },
            'generated': fields.Datetime.to_string(fields.Datetime.now()),
        }

    # ---------------------------------------------------------------- shared
    def _base_cards(self, c, recs, prev, approval, with_amount=True):
        total = len(recs)
        approved, refused, pending = self._approved(c, recs), self._refused(c, recs), self._pending(c, recs)
        amount = sum(r['_amount'] for r in recs)
        used = sum(r['_used'] for r in recs)
        cards = [{
            'key': 'total', 'label': _('Total Requests'), 'value': total, 'fmt': 'number',
            'icon': 'fa-file-text-o', 'color': '#4f46e5',
            'delta': _delta(total, len(prev) if prev is not None else None),
            'sub': _('vs previous period') if prev is not None else _('all records in range'),
            'domain': self._dom(c),
        }]
        if with_amount and c['has_amount']:
            cards.append({
                'key': 'amount', 'label': _('Total Amount'), 'value': _round(amount), 'fmt': 'money',
                'icon': 'fa-money', 'color': '#16a34a',
                'delta': _delta(amount, sum(r['_amount'] for r in prev) if prev is not None else None),
                'sub': _('Avg %s per request') % ('{money:%s}' % _round(amount / total if total else 0)),
                'domain': self._dom(c),
            })
        if with_amount and c['has_used']:
            cards.append({
                'key': 'used', 'label': _('Utilisation'), 'value': _pct(used, amount), 'fmt': 'percent',
                'icon': 'fa-pie-chart', 'color': '#0891b2',
                'sub': _('{money:%s} used of {money:%s}') % (_round(used), _round(amount)),
                'progress': _pct(used, amount),
            })
        if c['state']:
            cards.append({
                'key': 'approval_rate', 'label': _('Approval Rate'), 'value': _pct(len(approved), total),
                'fmt': 'percent', 'icon': 'fa-check-circle', 'color': '#22c55e',
                'sub': _('%s approved of %s') % (len(approved), total),
                'progress': _pct(len(approved), total),
                'domain': self._state_dom(c, c['approved_keys']),
            })
            cards.append({
                'key': 'pending', 'label': _('Awaiting Action'), 'value': len(pending), 'fmt': 'number',
                'icon': 'fa-hourglass-half', 'color': '#f59e0b',
                'sub': _('%s%% of requests') % _pct(len(pending), total),
                'domain': self._state_dom(c, c['pending_keys']),
            })
            cards.append({
                'key': 'refused', 'label': _('Refused'), 'value': len(refused), 'fmt': 'number',
                'icon': 'fa-times-circle', 'color': '#ef4444',
                'sub': _('Refusal rate %s%%') % _pct(len(refused), total),
                'domain': self._state_dom(c, c['refused_keys']),
            })
        if approval['enabled']:
            cards.append({
                'key': 'approval_speed', 'label': _('Avg. Time to Approve'), 'value': self._avg(approval['approve']),
                'fmt': 'hours', 'icon': 'fa-bolt', 'color': '#8b5cf6',
                'sub': _('First response in {hours:%s}') % self._avg(approval['first']),
            })
        return cards

    def _group(self, recs, keyfunc):
        groups = OrderedDict()
        for r in recs:
            key, name = keyfunc(r)
            g = groups.setdefault(key, {'id': key, 'name': name, 'recs': []})
            g['recs'].append(r)
        return groups

    def _dept_groups(self, c, recs):
        if not c['dept']:
            return OrderedDict()
        return self._group(recs, lambda r: _m2o(r.get(c['dept'])))

    def _label_for(self, c, key, value):
        """Return (key, label) for a field value of the source model."""
        if isinstance(value, (list, tuple)):
            return _m2o(value)
        if not value:
            return False, NOT_SET
        labels = c['state_labels'] if key == 'state' else c['type_labels'] if key == 'type' else {}
        return value, str(labels.get(value, value))

    def _trend_charts(self, c, recs, forecast=True):
        charts = []
        dated = [r for r in recs if r['_date']]
        if not dated:
            return charts
        # ---- daily (max. 92 days, ending with the last day of the range)
        end = c['ref_date'] if c['date_to'] else max(r['_date'] for r in dated)
        start = c['date_from'] or min(r['_date'] for r in dated)
        if start > end:
            start = end
        if (end - start).days > 91:
            start = end - timedelta(days=91)
        daily_count, daily_amount = defaultdict(int), defaultdict(float)
        for r in dated:
            daily_count[r['_date']] += 1
            daily_amount[r['_date']] += r['_amount']
        days, d = [], start
        while d <= end:
            days.append(d)
            d += timedelta(days=1)
        ds = [{'label': _('Requests'), 'data': [daily_count.get(x, 0) for x in days], 'kind': 'line', 'fill': True}]
        if c['has_amount']:
            ds.append({'label': _('Amount'), 'data': [_round(daily_amount.get(x, 0.0)) for x in days],
                       'kind': 'line', 'axis': 'right', 'fmt': 'money'})
        charts.append({'key': 'daily', 'title': _('Requests per Day'), 'type': 'line', 'size': 'full',
                       'labels': ['%02d %s' % (x.day, MONTHS[x.month - 1]) for x in days], 'datasets': ds})

        # ---- monthly with forecast
        m_count, m_amount = defaultdict(int), defaultdict(float)
        for r in dated:
            k = _month_key(r['_date'])
            m_count[k] += 1
            m_amount[k] += r['_amount']
        first = min(r['_date'] for r in dated).replace(day=1)
        last = end.replace(day=1)
        months, m = [], first
        while m <= last and len(months) < 36:
            months.append(_month_key(m))
            m = _shift_month(m, 1)
        months = months[-24:]
        counts = [m_count.get(k, 0) for k in months]
        amounts = [_round(m_amount.get(k, 0.0)) for k in months]
        labels = [_month_label(k) for k in months]
        ds = [{'label': _('Requests'), 'data': counts, 'kind': 'bar'}]
        if c['has_amount']:
            ds.append({'label': _('Amount'), 'data': amounts, 'kind': 'line', 'axis': 'right', 'fmt': 'money'})
        if forecast and len(months) >= 2:
            horizon = 3
            n_hist = max(2, c['cfg'].forecast_months or 6)
            series = amounts if c['has_amount'] else counts
            fc = _linreg_forecast(series[-n_hist:], horizon)
            nxt = _shift_month(last, 1)
            for i in range(horizon):
                labels.append(_month_label(_month_key(_shift_month(nxt, i))) + ' *')
            for d_ in ds:
                d_['data'] = d_['data'] + [None] * horizon
            fdata = [None] * (len(months) - 1) + [series[-1]] + [_round(v) for v in fc]
            ds.append({'label': _('Forecast'), 'data': fdata, 'kind': 'line', 'dashed': True,
                       'axis': 'right' if c['has_amount'] else None,
                       'fmt': 'money' if c['has_amount'] else 'number'})
        charts.append({'key': 'monthly', 'title': _('Monthly Requests & Forecast'), 'type': 'bar',
                       'size': 'half', 'labels': labels, 'datasets': ds,
                       'note': _('* projected with a linear trend of the last %s months') % (c['cfg'].forecast_months or 6)})
        return charts

    def _state_chart(self, c, recs, size='third'):
        if not c['state']:
            return []
        groups = self._group(recs, lambda r: self._label_for(c, 'state', r['_state']))
        order = list(c['state_labels'])
        items = sorted(groups.values(), key=lambda g: order.index(g['id']) if g['id'] in order else 99)
        return [{'key': 'state', 'title': _('Status Distribution'), 'type': 'doughnut', 'size': size,
                 'labels': [g['name'] for g in items],
                 'datasets': [{'label': _('Requests'), 'data': [len(g['recs']) for g in items]}],
                 'domains': [self._dom(c, [(c['state'], '=', g['id'])]) if g['id'] else False for g in items]}]

    def _type_chart(self, c, recs, size='third'):
        if not c['type'] or c['section']:
            return []
        groups = self._group(recs, lambda r: self._label_for(c, 'type', r.get(c['type'])))
        items = sorted(groups.values(), key=lambda g: -len(g['recs']))
        ds = [{'label': _('Requests'), 'data': [len(g['recs']) for g in items]}]
        return [{'key': 'type', 'title': _('Requests by Type'), 'type': 'pie', 'size': size,
                 'labels': [g['name'] for g in items], 'datasets': ds,
                 'domains': [self._dom(c, [(c['type'], '=', g['id'])]) if g['id'] else False for g in items]}]

    def _dept_charts(self, c, recs, size='half'):
        groups = self._dept_groups(c, recs)
        if not groups:
            return []
        items = sorted(groups.values(), key=lambda g: -len(g['recs']))[:12]
        charts = [{
            'key': 'dept_count', 'title': _('Requests by Department'), 'type': 'hbar', 'size': size,
            'labels': [g['name'] for g in items],
            'datasets': [{'label': _('Requests'), 'data': [len(g['recs']) for g in items]}],
            'domains': [self._dom(c, [(c['dept'], '=', g['id'])]) if g['id'] else False for g in items],
        }]
        if c['has_amount']:
            items = sorted(groups.values(), key=lambda g: -sum(r['_amount'] for r in g['recs']))[:12]
            ds = [{'label': _('Requested'), 'data': [_round(sum(r['_amount'] for r in g['recs'])) for g in items],
                   'fmt': 'money'}]
            if c['has_used']:
                ds.append({'label': _('Used'), 'data': [_round(sum(r['_used'] for r in g['recs'])) for g in items],
                           'fmt': 'money'})
            charts.append({'key': 'dept_amount', 'title': _('Expenditure by Department'), 'type': 'bar',
                           'size': size, 'fmt': 'money', 'labels': [g['name'] for g in items], 'datasets': ds,
                           'domains': [self._dom(c, [(c['dept'], '=', g['id'])]) if g['id'] else False
                                       for g in items]})
        return charts

    def _weekday_chart(self, c, recs, size='third'):
        counts = [0] * 7
        for r in recs:
            if r['_date']:
                counts[r['_date'].weekday()] += 1
        if not any(counts):
            return []
        return [{'key': 'weekday', 'title': _('Busiest Days of the Week'), 'type': 'bar', 'size': size,
                 'labels': WEEKDAYS, 'datasets': [{'label': _('Requests'), 'data': counts}]}]

    def _aging_chart(self, c, recs, size='third'):
        pending = self._pending(c, recs)
        if not pending:
            return []
        today = fields.Date.context_today(self)
        labels = [b[1] for b in AGING_BUCKETS]
        counts = OrderedDict((lbl, 0) for lbl in labels)
        for r in pending:
            ref = _to_date(r.get('create_date')) or r['_date'] or today
            counts[_bucket((today - ref).days, AGING_BUCKETS)] += 1
        return [{'key': 'aging', 'title': _('Pending Requests Ageing'), 'type': 'bar', 'size': size,
                 'labels': labels, 'datasets': [{'label': _('Pending'), 'data': list(counts.values())}]}]

    def _approval_chart(self, c, approval, size='third'):
        if not approval['enabled'] or not approval['approve']:
            return []
        labels = [b[1] for b in APPROVAL_BUCKETS]
        counts = OrderedDict((lbl, 0) for lbl in labels)
        for h in approval['approve']:
            counts[_bucket(h, APPROVAL_BUCKETS)] += 1
        return [{'key': 'approval_speed', 'title': _('Approval Turnaround'), 'type': 'bar', 'size': size,
                 'labels': labels, 'datasets': [{'label': _('Approvals'), 'data': list(counts.values())}]}]

    def _group_field_charts(self, c, recs):
        charts = []
        Model = c['Model']
        for f in c['cfg'].group_field_ids:
            if f.name not in Model._fields:
                continue
            sel = self._selection_map(Model, f.name) if f.ttype == 'selection' else {}

            def keyf(r, fname=f.name, sel=sel, ttype=f.ttype):
                v = r.get(fname)
                if ttype == 'boolean':
                    return bool(v), _('Yes') if v else _('No')
                if isinstance(v, (list, tuple)):
                    return _m2o(v)
                if v is False or v is None or v == '':
                    return False, NOT_SET
                return v, str(sel.get(v, v))
            groups = sorted(self._group(recs, keyf).values(), key=lambda g: -len(g['recs']))[:10]
            if not groups:
                continue
            ds = [{'label': _('Requests'), 'data': [len(g['recs']) for g in groups]}]
            if c['has_amount']:
                ds.append({'label': _('Amount'), 'data': [_round(sum(r['_amount'] for r in g['recs'])) for g in groups],
                           'fmt': 'money', 'kind': 'line', 'axis': 'right'})
            charts.append({'key': 'grp_%s' % f.name, 'title': _('By %s') % f.field_description,
                           'type': 'bar' if c['has_amount'] or len(groups) > 6 else 'doughnut', 'size': 'third',
                           'labels': [g['name'] for g in groups], 'datasets': ds,
                           'domains': [self._dom(c, [(f.name, '=', g['id'])])
                                       if (g['id'] not in (False, None) or f.ttype == 'boolean') else False
                                       for g in groups]})
        return charts

    def _dept_table(self, c, recs, approval):
        groups = self._dept_groups(c, recs)
        if not groups:
            return []
        cols = [{'key': 'name', 'label': _('Department'), 'fmt': 'text'},
                {'key': 'count', 'label': _('Requests'), 'fmt': 'number'}]
        if c['has_amount']:
            cols.append({'key': 'amount', 'label': _('Amount'), 'fmt': 'money'})
        if c['has_used']:
            cols += [{'key': 'used', 'label': _('Used'), 'fmt': 'money'},
                     {'key': 'util', 'label': _('Utilisation'), 'fmt': 'percent_bar'}]
        if c['state']:
            cols.append({'key': 'approval', 'label': _('Approval'), 'fmt': 'percent'})
        if approval['enabled']:
            cols.append({'key': 'speed', 'label': _('Avg. Approval'), 'fmt': 'hours'})
        rows = []
        for g in groups.values():
            rs = g['recs']
            amount = sum(r['_amount'] for r in rs)
            used = sum(r['_used'] for r in rs)
            hours = [approval['by_rec'][r['id']]['approve'] for r in rs
                     if 'approve' in approval['by_rec'].get(r['id'], {})]
            rows.append({'name': g['name'], 'count': len(rs), 'amount': _round(amount), 'used': _round(used),
                         'util': _pct(used, amount), 'approval': _pct(len(self._approved(c, rs)), len(rs)),
                         'speed': self._avg(hours),
                         '_domain': self._dom(c, [(c['dept'], '=', g['id'])]) if g['id'] else False})
        rows.sort(key=lambda x: (-x['amount'], -x['count']))
        return [{'key': 'dept_perf', 'title': _('Department Performance'), 'size': 'twothird',
                 'columns': cols, 'rows': rows}]

    def _forecast_table(self, c, recs):
        groups = self._dept_groups(c, recs)
        if not groups or not c['has_amount']:
            return [], []
        n = max(2, c['cfg'].forecast_months or 6)
        ref = c['ref_date'].replace(day=1)
        months = [_month_key(_shift_month(ref, -i)) for i in range(n - 1, -1, -1)]
        rows = []
        for g in groups.values():
            per = defaultdict(float)
            for r in g['recs']:
                if r['_date']:
                    per[_month_key(r['_date'])] += r['_amount']
            series = [per.get(m, 0.0) for m in months]
            nxt = _linreg_forecast(series, 1)[0]
            avg = sum(series) / len(series)
            rows.append({'name': g['name'], 'last': _round(series[-1]), 'avg': _round(avg),
                         'forecast': _round(nxt), 'trend': _delta(nxt, avg) if avg else 0.0,
                         '_domain': self._dom(c, [(c['dept'], '=', g['id'])]) if g['id'] else False})
        rows.sort(key=lambda x: -x['forecast'])
        table = {'key': 'forecast', 'title': _('Expenditure Forecast (next month)'), 'size': 'third',
                 'columns': [{'key': 'name', 'label': _('Department'), 'fmt': 'text'},
                             {'key': 'avg', 'label': _('Monthly Avg'), 'fmt': 'money'},
                             {'key': 'forecast', 'label': _('Forecast'), 'fmt': 'money'},
                             {'key': 'trend', 'label': _('Trend'), 'fmt': 'delta'}],
                 'rows': rows,
                 'note': _('Linear trend over the last %s months ending %s') % (n, _month_label(months[-1]))}
        return [table], rows

    def _people_table(self, c, recs, title=None, value='amount', limit=10, key='top_people'):
        if not c['emp']:
            return []
        groups = self._group(recs, lambda r: _m2o(r.get(c['emp'])))
        rows = []
        for g in groups.values():
            rows.append({'name': g['name'], 'count': len(g['recs']),
                         'amount': _round(sum(r['_amount'] for r in g['recs'])),
                         '_domain': self._dom(c, [(c['emp'], '=', g['id'])]) if g['id'] else False})
        rows.sort(key=lambda x: (-x['count'], -x['amount']))
        cols = [{'key': 'name', 'label': c['cfg'].employee_field_id.field_description or _('Requester'), 'fmt': 'text'},
                {'key': 'count', 'label': _('Requests'), 'fmt': 'number'}]
        if c['has_amount']:
            cols.append({'key': 'amount', 'label': _('Amount'), 'fmt': 'money'})
        return [{'key': key, 'title': title or _('Top Requesters'), 'size': 'third', 'columns': cols,
                 'rows': rows[:limit]}]

    def _approver_table(self, c, approval):
        if not approval['enabled'] or not approval['approvers']:
            return []
        rows = [{'name': name, 'count': v['count'], 'speed': round(v['hours'] / v['count'], 1) if v['count'] else 0}
                for name, v in approval['approvers'].items()]
        rows.sort(key=lambda x: x['speed'])
        return [{'key': 'approvers', 'title': _('Approver Response Time'), 'size': 'third',
                 'columns': [{'key': 'name', 'label': _('Approver'), 'fmt': 'text'},
                             {'key': 'count', 'label': _('Approvals'), 'fmt': 'number'},
                             {'key': 'speed', 'label': _('Avg. Time'), 'fmt': 'hours'}],
                 'rows': rows[:10]}]

    def _recent(self, c, recs):
        cfg, Model = c['cfg'], c['Model']
        flds = [f for f in cfg.list_field_ids if f.name in Model._fields]
        columns = []
        if not flds:
            columns.append({'key': 'display_name', 'label': _('Reference'), 'fmt': 'text'})
            for key, label in (('date', None), ('emp', None), ('dept', None), ('state', None)):
                if c[key]:
                    columns.append({'key': c[key], 'label': Model._fields[c[key]].string, 'fmt': 'text'})
        else:
            for f in flds:
                fmt = 'money' if f.ttype == 'monetary' else 'number' if f.ttype in ('float', 'integer') else 'text'
                columns.append({'key': f.name, 'label': f.field_description, 'fmt': fmt})
        if c['has_amount'] and not any(col['key'] == '_amount' for col in columns) and c['lines']:
            columns.append({'key': '_amount', 'label': _('Amount'), 'fmt': 'money'})
        need = [col['key'] for col in columns if col['key'] not in ('_amount',)]
        sample = recs[:max(cfg.recent_limit or 10, 1)]
        values = {}
        if sample:
            extra = [k for k in need if k not in sample[0]]
            if extra:
                for v in Model.browse([r['id'] for r in sample]).read(extra):
                    values[v['id']] = v
        sels = {k: self._selection_map(Model, k) for k in need
                if k in Model._fields and Model._fields[k].type == 'selection'}
        rows = []
        for r in sample:
            row = {'_id': r['id']}
            src = dict(r, **values.get(r['id'], {}))
            for col in columns:
                k = col['key']
                v = src.get(k)
                if k in sels:
                    v = sels[k].get(v, v or '')
                elif isinstance(v, (list, tuple)):
                    v = v[1] if len(v) == 2 and isinstance(v[0], int) and isinstance(v[1], str) else len(v)
                elif isinstance(v, datetime):
                    v = fields.Datetime.to_string(v)[:16]
                elif isinstance(v, date):
                    v = fields.Date.to_string(v)
                elif isinstance(v, bool):
                    v = (_('Yes') if v else '') if Model._fields.get(k) and Model._fields[k].type == 'boolean' else ''
                row[k] = v
            row['_state'] = c['state_labels'].get(r['_state'], r['_state'] or '') if c['state'] else ''
            row['_state_class'] = self._state_class(c, r['_state'])
            rows.append(row)
        return {'columns': columns, 'rows': rows, 'state_col': c['state'] or False}

    @staticmethod
    def _state_class(c, state):
        if state in c['refused_keys']:
            return 'danger'
        if state in c['done_keys']:
            return 'success'
        if state in c['approved_keys']:
            return 'info'
        if state in c['pending_keys']:
            return 'warning'
        return 'muted'

    def _insights(self, c, recs, approval, forecast_rows=None):
        out = []
        if not recs:
            return out
        groups = self._dept_groups(c, recs)
        if groups:
            top = max(groups.values(), key=lambda g: len(g['recs']))
            out.append({'icon': 'fa-trophy', 'color': '#4f46e5', 'text': _(
                '<b>%s</b> raised the most requests (%s, %s%% of total).') % (
                _e(top['name']), len(top['recs']), _pct(len(top['recs']), len(recs)))})
            if c['has_amount']:
                top_amt = max(groups.values(), key=lambda g: sum(r['_amount'] for r in g['recs']))
                out.append({'icon': 'fa-money', 'color': '#16a34a', 'text': _(
                    '<b>%s</b> has the highest expenditure: {money:%s}.') % (
                    _e(top_amt['name']), _round(sum(r['_amount'] for r in top_amt['recs'])))})
            if c['has_used']:
                util = [(g, _pct(sum(r['_used'] for r in g['recs']), sum(r['_amount'] for r in g['recs'])))
                        for g in groups.values() if sum(r['_amount'] for r in g['recs'])]
                if util:
                    best = max(util, key=lambda x: x[1])
                    out.append({'icon': 'fa-pie-chart', 'color': '#0891b2', 'text': _(
                        '<b>%s</b> has the highest utilisation at %s%%.') % (_e(best[0]['name']), best[1])})
            if approval['enabled']:
                speeds = []
                for g in groups.values():
                    hrs = [approval['by_rec'][r['id']]['approve'] for r in g['recs']
                           if 'approve' in approval['by_rec'].get(r['id'], {})]
                    if hrs:
                        speeds.append((g['name'], sum(hrs) / len(hrs)))
                if speeds:
                    fast = min(speeds, key=lambda x: x[1])
                    slow = max(speeds, key=lambda x: x[1])
                    out.append({'icon': 'fa-bolt', 'color': '#8b5cf6', 'text': _(
                        'Fastest approvals: <b>%s</b> ({hours:%s}); slowest: <b>%s</b> ({hours:%s}).') % (
                        _e(fast[0]), round(fast[1], 1), _e(slow[0]), round(slow[1], 1))})
        if forecast_rows:
            top_f = forecast_rows[0]
            out.append({'icon': 'fa-line-chart', 'color': '#ea580c', 'text': _(
                '<b>%s</b> is forecast to spend the most next month: {money:%s}.') % (_e(top_f['name']), top_f['forecast'])})
        dated = [r['_date'] for r in recs if r['_date']]
        if dated:
            per_day = defaultdict(int)
            for d in dated:
                per_day[d] += 1
            peak = max(per_day.items(), key=lambda x: x[1])
            wd = defaultdict(int)
            for d in dated:
                wd[d.weekday()] += 1
            busiest = max(wd.items(), key=lambda x: x[1])[0]
            out.append({'icon': 'fa-calendar-check-o', 'color': '#db2777', 'text': _(
                'Peak day was <b>%s</b> with %s requests; <b>%s</b> is the busiest weekday.') % (
                fields.Date.to_string(peak[0]), peak[1], WEEKDAYS[busiest])})
        pending = self._pending(c, recs)
        if pending:
            today = fields.Date.context_today(self)
            old = [r for r in pending if (today - (_to_date(r.get('create_date')) or today)).days > 7]
            if old:
                out.append({'icon': 'fa-exclamation-triangle', 'color': '#f59e0b', 'text': _(
                    '<b>%s</b> pending request(s) have been waiting for more than 7 days.') % len(old)})
        return out

    # -------------------------------------------------------------- overview
    def _build_overview(self, c, recs, prev, approval):
        forecast_tables, forecast_rows = self._forecast_table(c, recs)
        charts = []
        charts += self._trend_charts(c, recs)
        charts += self._state_chart(c, recs, size='third' if c['type'] else 'half')
        charts += self._type_chart(c, recs, size='third')
        charts += self._dept_charts(c, recs)
        charts += self._weekday_chart(c, recs)
        charts += self._approval_chart(c, approval)
        charts += self._aging_chart(c, recs)
        charts += self._group_field_charts(c, recs)
        tables = []
        tables += self._dept_table(c, recs, approval)
        tables += forecast_tables
        tables += self._type_table(c, recs)
        tables += self._people_table(c, recs)
        tables += self._approver_table(c, approval)
        return {
            'cards': self._base_cards(c, recs, prev, approval),
            'charts': charts,
            'tables': tables,
            'insights': self._insights(c, recs, approval, forecast_rows),
            'recent': self._recent(c, recs),
        }

    def _type_table(self, c, recs):
        if not c['type'] or c['section']:
            return []
        groups = self._group(recs, lambda r: self._label_for(c, 'type', r.get(c['type'])))
        cols = [{'key': 'name', 'label': _('Type'), 'fmt': 'text'},
                {'key': 'count', 'label': _('Requests'), 'fmt': 'number'}]
        if c['has_amount']:
            cols.append({'key': 'amount', 'label': _('Amount'), 'fmt': 'money'})
        if c['state']:
            cols.append({'key': 'approval', 'label': _('Approval'), 'fmt': 'percent'})
        rows = [{'name': g['name'], 'count': len(g['recs']),
                 'amount': _round(sum(r['_amount'] for r in g['recs'])),
                 'approval': _pct(len(self._approved(c, g['recs'])), len(g['recs'])),
                 '_domain': self._dom(c, [(c['type'], '=', g['id'])]) if g['id'] else False}
                for g in groups.values()]
        rows.sort(key=lambda x: -x['count'])
        return [{'key': 'by_type', 'title': _('Summary by Type'), 'size': 'third', 'columns': cols, 'rows': rows}]

    # --------------------------------------------------------------- section
    def _build_section(self, c, recs, prev, approval):
        kind = c['section'].kind
        builder = getattr(self, '_kind_%s' % kind, None)
        extra = builder(c, recs, prev, approval) if builder else {}
        generic_amount = kind in ('generic', 'accounting')
        cards = self._base_cards(c, recs, prev, approval, with_amount=generic_amount)
        cards = cards[:1] + extra.get('cards', []) + cards[1:]
        forecast_tables, forecast_rows = self._forecast_table(c, recs) if generic_amount or kind in (
            'cash_advance', 'procurement', 'store') else ([], [])
        charts = extra.get('charts_first', [])
        charts += self._trend_charts(c, recs)
        charts += self._state_chart(c, recs)
        charts += extra.get('charts', [])
        if not extra.get('skip_dept'):
            charts += self._dept_charts(c, recs)
        charts += self._approval_chart(c, approval)
        charts += self._aging_chart(c, recs)
        if kind == 'accounting':
            charts += self._group_field_charts(c, recs)
        tables = extra.get('tables_first', [])
        if not extra.get('skip_dept'):
            tables += self._dept_table(c, recs, approval)
        tables += forecast_tables
        tables += extra.get('tables', [])
        if not extra.get('skip_people'):
            tables += self._people_table(c, recs)
        tables += self._approver_table(c, approval)
        insights = extra.get('insights', []) + self._insights(c, recs, approval, forecast_rows)
        return {'cards': cards, 'charts': charts, 'tables': tables, 'insights': insights,
                'recent': self._recent(c, recs)}

    # ---- cash advance
    def _kind_cash_advance(self, c, recs, prev, approval):
        approved = self._approved(c, recs)
        retired = [r for r in approved if r['_used'] > 0 or r['_state'] in c['done_keys']]
        retired_ids = {r['id'] for r in retired}
        unretired = [r for r in approved if r['id'] not in retired_ids]
        advanced = sum(r['_amount'] for r in approved)
        spent = sum(r['_used'] for r in retired)
        retired_adv = sum(r['_amount'] for r in retired)
        outstanding = sum(r['_amount'] for r in unretired)
        cards = [
            {'key': 'advanced', 'label': _('Advances Approved'), 'value': _round(advanced), 'fmt': 'money',
             'icon': 'fa-money', 'color': '#16a34a', 'sub': _('%s approved advance(s)') % len(approved),
             'domain': self._state_dom(c, c['approved_keys'])},
            {'key': 'retired', 'label': _('Amount Retired'), 'value': _round(spent), 'fmt': 'money',
             'icon': 'fa-check-square-o', 'color': '#0891b2',
             'sub': _('Retirement rate %s%%') % _pct(len(retired), len(approved)),
             'progress': _pct(len(retired), len(approved))},
            {'key': 'outstanding', 'label': _('Outstanding (Unretired)'), 'value': _round(outstanding),
             'fmt': 'money', 'icon': 'fa-exclamation-circle', 'color': '#ef4444',
             'sub': _('%s advance(s) not retired') % len(unretired)},
            {'key': 'util', 'label': _('Utilisation of Retired'), 'value': _pct(spent, retired_adv),
             'fmt': 'percent', 'icon': 'fa-pie-chart', 'color': '#8b5cf6',
             'sub': _('Balance to refund {money:%s}') % _round(max(retired_adv - spent, 0)),
             'progress': _pct(spent, retired_adv)},
        ]
        months = defaultdict(lambda: [0.0, 0.0])
        for r in approved:
            if r['_date']:
                months[_month_key(r['_date'])][0] += r['_amount']
                months[_month_key(r['_date'])][1] += r['_used']
        keys = sorted(months)[-12:]
        charts = [{'key': 'adv_vs_ret', 'title': _('Advanced vs Retired (monthly)'), 'type': 'bar', 'size': 'half',
                   'fmt': 'money', 'labels': [_month_label(k) for k in keys],
                   'datasets': [{'label': _('Advanced'), 'data': [_round(months[k][0]) for k in keys]},
                                {'label': _('Retired / Used'), 'data': [_round(months[k][1]) for k in keys]}]}]
        tables = []
        if c['emp'] and unretired:
            groups = self._group(unretired, lambda r: _m2o(r.get(c['emp'])))
            rows = sorted([{'name': g['name'], 'count': len(g['recs']),
                            'amount': _round(sum(r['_amount'] for r in g['recs'])),
                            'oldest': fields.Date.to_string(min(r['_date'] for r in g['recs'] if r['_date']))
                            if any(r['_date'] for r in g['recs']) else '',
                            '_domain': self._dom(c, [('id', 'in', [r['id'] for r in g['recs']])])}
                           for g in groups.values()], key=lambda x: -x['amount'])
            tables.append({'key': 'unretired', 'title': _('Unretired Advances by Staff'), 'size': 'third',
                           'columns': [{'key': 'name', 'label': _('Employee'), 'fmt': 'text'},
                                       {'key': 'count', 'label': _('Advances'), 'fmt': 'number'},
                                       {'key': 'amount', 'label': _('Outstanding'), 'fmt': 'money'},
                                       {'key': 'oldest', 'label': _('Oldest'), 'fmt': 'text'}],
                           'rows': rows[:15]})
        return {'cards': cards, 'charts': charts, 'tables': tables}

    # ---- retirement / SOE
    def _kind_retirement(self, c, recs, prev, approval):
        amount = sum(r['_amount'] for r in recs)
        used = sum(r['_used'] for r in recs)
        over = [r for r in recs if r['_used'] > r['_amount'] > 0]
        cards = [
            {'key': 'advanced', 'label': _('Amount Advanced'), 'value': _round(amount), 'fmt': 'money',
             'icon': 'fa-money', 'color': '#16a34a', 'domain': self._dom(c)},
            {'key': 'spent', 'label': _('Amount Spent'), 'value': _round(used), 'fmt': 'money',
             'icon': 'fa-shopping-bag', 'color': '#0891b2', 'sub': _('%s%% of advance') % _pct(used, amount),
             'progress': _pct(used, amount)},
            {'key': 'balance', 'label': _('Balance (to refund)'), 'value': _round(amount - used), 'fmt': 'money',
             'icon': 'fa-undo', 'color': '#ca8a04', 'sub': _('Negative means over-spent')},
            {'key': 'over', 'label': _('Over-spent Retirements'), 'value': len(over), 'fmt': 'number',
             'icon': 'fa-warning', 'color': '#ef4444', 'sub': _('Spent above advance'),
             'domain': self._dom(c, [('id', 'in', [r['id'] for r in over])]) if over else False},
        ]
        groups = self._dept_groups(c, recs)
        charts = []
        if groups:
            items = sorted(groups.values(), key=lambda g: -sum(r['_amount'] for r in g['recs']))[:12]
            charts.append({'key': 'soe_dept', 'title': _('Advanced vs Spent by Department'), 'type': 'bar',
                           'size': 'half', 'fmt': 'money', 'labels': [g['name'] for g in items],
                           'datasets': [
                               {'label': _('Advanced'), 'data': [_round(sum(r['_amount'] for r in g['recs'])) for g in items]},
                               {'label': _('Spent'), 'data': [_round(sum(r['_used'] for r in g['recs'])) for g in items]}]})
        return {'cards': cards, 'charts': charts}

    # ---- procurement
    def _kind_procurement(self, c, recs, prev, approval):
        section = c['section']
        amount = sum(r['_amount'] for r in recs)
        cards = [{'key': 'value', 'label': _('Requested Value'), 'value': _round(amount), 'fmt': 'money',
                  'icon': 'fa-money', 'color': '#16a34a', 'domain': self._dom(c),
                  'sub': _('Avg {money:%s}') % _round(amount / len(recs) if recs else 0)}]
        charts, tables = [], []
        po_f = section.po_field_id.name if section.po_field_id and section.po_field_id.name in c['Model']._fields else False
        if po_f:
            field = c['Model']._fields[po_f]
            PO = self.env[field.comodel_name]
            rec_pos = {}
            for r in recs:
                v = r.get(po_f)
                if field.type == 'many2one':
                    rec_pos[r['id']] = [v[0]] if v else []
                else:
                    rec_pos[r['id']] = list(v or [])
            po_ids = list({i for ids in rec_pos.values() for i in ids})
            pos = []
            if po_ids and PO.check_access_rights('read', raise_exception=False):
                want = [f for f in ('amount_total', 'state', 'partner_id', 'date_order', 'name') if f in PO._fields]
                for chunk in _chunks(po_ids):
                    pos += PO.browse(chunk).read(want)
            po_total = sum(p.get('amount_total') or 0.0 for p in pos)
            with_po = [r for r in recs if rec_pos.get(r['id'])]
            approved = self._approved(c, recs)
            req_with_po_value = sum(r['_amount'] for r in with_po)
            cards += [
                {'key': 'po_count', 'label': _('Purchase Orders'), 'value': len(pos), 'fmt': 'number',
                 'icon': 'fa-shopping-cart', 'color': '#db2777',
                 'sub': _('from %s request(s)') % len(with_po)},
                {'key': 'po_value', 'label': _('PO Value'), 'value': _round(po_total), 'fmt': 'money',
                 'icon': 'fa-credit-card', 'color': '#2563eb',
                 'sub': _('Variance vs request {money:%s}') % _round(req_with_po_value - po_total)},
                {'key': 'conversion', 'label': _('Request → PO Conversion'),
                 'value': _pct(len(with_po), len(approved) or len(recs)), 'fmt': 'percent',
                 'icon': 'fa-random', 'color': '#0891b2', 'progress': _pct(len(with_po), len(approved) or len(recs)),
                 'sub': _('of approved requests have a PO')},
            ]
            if pos:
                sel = self._selection_map(PO, 'state')
                st = defaultdict(int)
                for p in pos:
                    st[sel.get(p.get('state'), p.get('state') or NOT_SET)] += 1
                charts.append({'key': 'po_state', 'title': _('Purchase Order Status'), 'type': 'doughnut',
                               'size': 'third', 'labels': list(st), 'datasets': [{'label': _('POs'), 'data': list(st.values())}]})
                vend = defaultdict(lambda: [0, 0.0])
                for p in pos:
                    name = _m2o(p.get('partner_id'))[1]
                    vend[name][0] += 1
                    vend[name][1] += p.get('amount_total') or 0.0
                rows = sorted([{'name': k, 'count': v[0], 'amount': _round(v[1])} for k, v in vend.items()],
                              key=lambda x: -x['amount'])
                tables.append({'key': 'vendors', 'title': _('Top Vendors'), 'size': 'third',
                               'columns': [{'key': 'name', 'label': _('Vendor'), 'fmt': 'text'},
                                           {'key': 'count', 'label': _('POs'), 'fmt': 'number'},
                                           {'key': 'amount', 'label': _('Value'), 'fmt': 'money'}],
                               'rows': rows[:10]})
                charts.append({'key': 'vendors', 'title': _('Spend by Vendor'), 'type': 'hbar', 'size': 'third',
                               'fmt': 'money', 'labels': [r['name'] for r in rows[:8]],
                               'datasets': [{'label': _('PO Value'), 'data': [r['amount'] for r in rows[:8]]}]})
        tables += self._items_table(c, recs)
        return {'cards': cards, 'charts': charts, 'tables': tables}

    # ---- store / material
    def _kind_store(self, c, recs, prev, approval):
        qty = sum(r['_qty'] for r in recs)
        amount = sum(r['_amount'] for r in recs)
        done = [r for r in recs if r['_state'] in c['done_keys']]
        items = {i[0] for r in recs for i in r['_items'] if i[0]}
        cards = [
            {'key': 'qty', 'label': _('Items Requested'), 'value': _round(qty, 2), 'fmt': 'number',
             'icon': 'fa-cubes', 'color': '#0891b2', 'sub': _('%s distinct item(s)') % len(items)},
            {'key': 'value', 'label': _('Requested Value'), 'value': _round(amount), 'fmt': 'money',
             'icon': 'fa-money', 'color': '#16a34a'},
            {'key': 'fulfil', 'label': _('Fulfilment Rate'), 'value': _pct(len(done), len(recs)), 'fmt': 'percent',
             'icon': 'fa-truck', 'color': '#8b5cf6', 'progress': _pct(len(done), len(recs)),
             'sub': _('%s request(s) issued') % len(done), 'domain': self._state_dom(c, c['done_keys'])},
        ]
        charts = []
        rows = self._items_rows(recs)
        if rows:
            charts.append({'key': 'top_items', 'title': _('Most Requested Items'), 'type': 'hbar', 'size': 'half',
                           'labels': [r['name'] for r in rows[:10]],
                           'datasets': [{'label': _('Quantity'), 'data': [r['qty'] for r in rows[:10]]}]})
        groups = self._dept_groups(c, recs)
        if groups and c['has_qty']:
            g_items = sorted(groups.values(), key=lambda g: -sum(r['_qty'] for r in g['recs']))[:10]
            charts.append({'key': 'dept_qty', 'title': _('Quantity by Department'), 'type': 'bar', 'size': 'half',
                           'labels': [g['name'] for g in g_items],
                           'datasets': [{'label': _('Quantity'), 'data': [_round(sum(r['_qty'] for r in g['recs'])) for g in g_items]}]})
        return {'cards': cards, 'charts': charts, 'tables': self._items_table(c, recs)}

    def _items_rows(self, recs):
        agg = {}
        for r in recs:
            seen = set()
            for key, name, q, a in r['_items']:
                k = key or name
                row = agg.setdefault(k, {'name': name or NOT_SET, 'qty': 0.0, 'amount': 0.0, 'count': 0})
                row['qty'] += q
                row['amount'] += a
                if k not in seen:
                    row['count'] += 1
                    seen.add(k)
        rows = sorted(agg.values(), key=lambda x: (-x['qty'], -x['amount']))
        for row in rows:
            row['qty'] = _round(row['qty'])
            row['amount'] = _round(row['amount'])
        return rows

    def _items_table(self, c, recs):
        rows = self._items_rows(recs)
        if not rows:
            return []
        cols = [{'key': 'name', 'label': _('Item'), 'fmt': 'text'},
                {'key': 'count', 'label': _('Requests'), 'fmt': 'number'},
                {'key': 'qty', 'label': _('Qty'), 'fmt': 'number'}]
        if c['has_amount']:
            cols.append({'key': 'amount', 'label': _('Value'), 'fmt': 'money'})
        return [{'key': 'items', 'title': _('Top Requested Items'), 'size': 'third', 'columns': cols, 'rows': rows[:15]}]

    # ---- leave
    def _kind_leave(self, c, recs, prev, approval):
        section = c['section']
        days_f = section.leave_days_field_id.name if section.leave_days_field_id and \
            section.leave_days_field_id.name in c['Model']._fields else False

        def days(r):
            return float(r.get(days_f) or 0.0) if days_f else 1.0
        approved = self._approved(c, recs)
        not_approved = [r for r in recs if r['_state'] in c['refused_keys'] | c['pending_keys']]
        total_days = sum(days(r) for r in recs)
        approved_days = sum(days(r) for r in approved)
        emps = {_m2o(r.get(c['emp']))[0] for r in recs if c['emp'] and r.get(c['emp'])}
        cards = [] if not days_f else [
            {'key': 'days', 'label': _('Leave Days Requested'),
             'value': _round(total_days, 1), 'fmt': 'number', 'icon': 'fa-calendar', 'color': '#7c3aed',
             'sub': _('%s day(s) approved') % _round(approved_days, 1)}]
        cards += [
            {'key': 'not_approved', 'label': _('Not Approved'), 'value': len(not_approved), 'fmt': 'number',
             'icon': 'fa-ban', 'color': '#ef4444', 'sub': _('pending or refused'),
             'domain': self._state_dom(c, c['refused_keys'] | c['pending_keys'])},
            {'key': 'staff', 'label': _('Staff on Leave'), 'value': len(emps), 'fmt': 'number',
             'icon': 'fa-users', 'color': '#0891b2',
             'sub': _('Avg %s day(s) per request') % (round(total_days / len(recs), 1) if recs else 0)},
        ]
        groups = self._dept_groups(c, recs)
        charts, tables, insights = [], [], []
        if groups:
            headcount = {}
            dept_model = c['Model']._fields[c['dept']].comodel_name
            if dept_model == 'hr.department' and 'hr.employee' in self.env:
                ids = [g['id'] for g in groups.values() if g['id']]
                try:
                    for g in self.env['hr.employee'].sudo().read_group(
                            [('department_id', 'in', ids)], ['department_id'], ['department_id'], lazy=False):
                        if g.get('department_id'):
                            headcount[g['department_id'][0]] = g.get('__count') or g.get('department_id_count') or 0
                except Exception:
                    headcount = {}
            rows = []
            for g in groups.values():
                rs = g['recs']
                d = sum(days(r) for r in rs)
                staff = len({_m2o(r.get(c['emp']))[0] for r in rs if c['emp'] and r.get(c['emp'])})
                hc = headcount.get(g['id'], 0)
                rows.append({'name': g['name'], 'count': len(rs), 'days': _round(d, 1), 'headcount': hc,
                             'per_emp': round(d / hc, 1) if hc else 0.0, 'coverage': _pct(staff, hc),
                             'refused': len(self._refused(c, rs)),
                             '_domain': self._dom(c, [(c['dept'], '=', g['id'])]) if g['id'] else False})
            rows.sort(key=lambda x: -x['days'])
            cols = [{'key': 'name', 'label': _('Department'), 'fmt': 'text'},
                    {'key': 'count', 'label': _('Requests'), 'fmt': 'number'},
                    {'key': 'days', 'label': _('Days'), 'fmt': 'number'}]
            if headcount:
                cols += [{'key': 'headcount', 'label': _('Headcount'), 'fmt': 'number'},
                         {'key': 'per_emp', 'label': _('Days / Employee'), 'fmt': 'number'},
                         {'key': 'coverage', 'label': _('Staff who took leave'), 'fmt': 'percent_bar'}]
            cols.append({'key': 'refused', 'label': _('Refused'), 'fmt': 'number'})
            tables.append({'key': 'leave_util', 'title': _('Leave Utilisation by Department'), 'size': 'twothird',
                           'columns': cols, 'rows': rows})
            top = rows[:12]
            charts.append({'key': 'leave_dept', 'title': _('Leave Days by Department') if days_f else _('Leave by Department'),
                           'type': 'bar', 'size': 'half', 'labels': [r['name'] for r in top],
                           'datasets': [{'label': _('Days') if days_f else _('Requests'),
                                         'data': [r['days'] if days_f else r['count'] for r in top]},
                                        {'label': _('Refused'), 'data': [r['refused'] for r in top]}],
                           'domains': [r['_domain'] for r in top]})
            share = sorted(rows, key=lambda x: -x['days'])[:8]
            charts.append({'key': 'leave_share', 'title': _('Leave Distribution'), 'type': 'doughnut', 'size': 'third',
                           'labels': [r['name'] for r in share],
                           'datasets': [{'label': _('Days'), 'data': [r['days'] for r in share]}]})
            if rows:
                insights.append({'icon': 'fa-calendar', 'color': '#7c3aed', 'text': _(
                    '<b>%s</b> has the most leave: %s day(s) across %s request(s).') % (
                    _e(rows[0]['name']), rows[0]['days'], rows[0]['count'])})
        if c['emp']:
            eg = self._group(recs, lambda r: _m2o(r.get(c['emp'])))
            erows = sorted([{'name': g['name'], 'count': len(g['recs']), 'days': _round(sum(days(r) for r in g['recs']), 1),
                             '_domain': self._dom(c, [(c['emp'], '=', g['id'])]) if g['id'] else False}
                            for g in eg.values()], key=lambda x: -x['days'])
            tables.append({'key': 'leave_staff', 'title': _('Staff with Most Leave'), 'size': 'third',
                           'columns': [{'key': 'name', 'label': _('Employee'), 'fmt': 'text'},
                                       {'key': 'count', 'label': _('Requests'), 'fmt': 'number'},
                                       {'key': 'days', 'label': _('Days'), 'fmt': 'number'}],
                           'rows': erows[:10]})
        charts += self._weekday_chart(c, recs)
        return {'cards': cards, 'charts': charts, 'tables_first': tables, 'insights': insights, 'skip_dept': True,
                'skip_people': True}

    # ---- accounting: generic amounts + type split
    def _kind_accounting(self, c, recs, prev, approval):
        cards, charts = [], []
        if c['type']:
            groups = self._group(recs, lambda r: self._label_for(c, 'type', r.get(c['type'])))
            items = sorted(groups.values(), key=lambda g: -sum(r['_amount'] for r in g['recs']))
            if len(items) > 1:
                charts.append({'key': 'acc_type', 'title': _('Amount by Type'), 'type': 'doughnut', 'size': 'third',
                               'fmt': 'money', 'labels': [g['name'] for g in items],
                               'datasets': [{'label': _('Amount'), 'data': [_round(sum(r['_amount'] for r in g['recs'])) for g in items]}],
                               'domains': [self._dom(c, [(c['type'], '=', g['id'])]) for g in items]})
        return {'cards': cards, 'charts': charts}
