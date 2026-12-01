# -*- coding: utf-8 -*-
{
    'name': 'Dynamic Reporting Dashboard',
    'version': '17.0.1.0.0',
    'summary': 'Configurable analytics dashboards for any model: requests, approvals, expenditure, leave, accounting',
    'description': """
Dynamic Reporting Dashboard
===========================
* Configure any model as a dashboard: date, status, department, employee, branch, type and amount fields.
* Amounts from a field on the record or summed from lines (sub-total, used amount, quantity, item).
* Side menu of dashboards with icons; each dashboard can have sub reports (cash advance, retirement,
  procurement, store, leave, accounting or generic) filtered by a domain.
* KPIs with period comparison, daily / monthly trends, linear expenditure forecast, department performance,
  utilisation, approval rate, approval turnaround from the chatter tracking log, approver response time,
  pending ageing, top requesters, unretired advances, PO conversion, top items, leave utilisation, CSV export.
* Presets for Request Applications (memo.model) and Accounting (account.move) are created automatically.
""",
    'category': 'Productivity',
    'author': 'Custom',
    'license': 'LGPL-3',
    'depends': ['base', 'web', 'mail'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/dashboard_actions.xml',
        'views/dashboard_config_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'dynamic_report_dashboard/static/src/scss/dynamic_dashboard.scss',
            'dynamic_report_dashboard/static/src/js/dynamic_dashboard.js',
            'dynamic_report_dashboard/static/src/xml/dynamic_dashboard.xml',
        ],
    },
    'images': ['static/description/icon.png'],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': True,
}
