{
    'name': 'ADI Sales Order Customisations',
    'version': '17.0.1.24.0',
    'summary': 'ADI Sales and Contract Review process enhancements',
    'author': 'Applied Dynamics International',
    'category': 'Sales/Sales',
    'license': 'LGPL-3',

    'depends': [
        'sale_management',
    ],

    'data': [
        # Security and access control
        'security/ir.model.access.csv',
        'security/sale_approval_security.xml',

        # Approval configuration
        'data/sale_approval_type_data.xml',
        'data/sale_workflow_data.xml',

        # User interface
        'views/sale_approval_type_views.xml',
        'wizard/sale_approval_reset_wizard_views.xml',
        'wizard/sale_workflow_wizard_views.xml',
        'wizard/sale_pov_wizard_views.xml',
        'wizard/sale_final_approval_wizard_views.xml',
        'wizard/sale_pov_check_wizard_views.xml',
        'views/sale_order_views.xml',
        'views/contract_reporting_views.xml',
    ],

    'assets': {
        'web.assets_backend': [
            'adi_salesorder_custom/static/src/scss/process_guidance.scss',
            'adi_salesorder_custom/static/src/xml/contract_review_message.xml',
        ],
    },

    'installable': True,
    'application': False,
    'auto_install': False,
}