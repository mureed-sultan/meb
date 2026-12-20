{
    'name': 'Mardan Edge Banding & CNC Carving',
    'version': '20.0.1',
    'summary': 'Customer bookings, cutting lists, edging and standard sales/accounting',
    'category': 'Manufacturing',
    'license': 'LGPL-3',
    'author': 'Mardan Edge Banding & CNC Carving',
    'depends': ['website', 'sale_management', 'account', 'phone_validation', 'base_report_wkhtmltox', 'web_tour'],
    'data': [
        'security/groups.xml', 'security/ir.access.csv', 'security/rules.xml',
        'data/sequences.xml', 'data/mail_template.xml', 'wizard/ledger_views.xml', 'views/project_views.xml', 'views/catalog_views.xml', 'views/booking_views.xml', 'views/inventory_views.xml', 'views/dashboard_views.xml',
        'wizard/advance_views.xml', 'views/settings_views.xml', 'views/portal_templates.xml',
        'report/reports.xml', 'report/bill_templates.xml', 'report/workshop_templates.xml', 'report/ledger_templates.xml', 'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': ['meb/static/src/project_picker.js', 'meb/static/src/project_picker.xml', 'meb/static/src/cutting_lines.js', 'meb/static/src/cutting_plan.js', 'meb/static/src/cutting_plan.xml', 'meb/static/src/booking_jobs.js', 'meb/static/src/booking_jobs.xml', 'meb/static/src/booking_backend.scss'],
        'web.assets_frontend': [
            'meb/static/src/calculations.js', 'meb/static/src/cutting_grid.js',
            'meb/static/src/cutting_grid.xml', 'meb/static/src/booking.js',
            'meb/static/src/carpenter_dashboard.js', 'meb/static/src/booking.scss',
            'meb/static/src/carpenter_portal.scss',
        ],
        'web.assets_tests': ['meb/static/tests/booking_tour.js'],
        'web.assets_unit_tests': [
            'meb/static/src/calculations.js', 'meb/static/src/cutting_grid.js',
            'meb/static/src/cutting_grid.xml', 'meb/static/src/cutting_plan.js',
            'meb/static/src/cutting_plan.xml', 'meb/static/tests/**/*.test.js',
            'meb/static/src/booking_jobs.js', 'meb/static/src/booking_jobs.xml', 'meb/static/src/cutting_lines.js',
        ],
    },
    'external_dependencies': {'python': ['pypdf', 'phonenumbers', 'Pillow']},
    'application': True,
    'installable': True,
}
