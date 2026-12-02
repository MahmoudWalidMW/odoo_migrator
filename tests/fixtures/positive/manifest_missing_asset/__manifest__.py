{
    'name': 'Missing Asset Path Fixture',
    'version': '17.0.1.0.0',
    'depends': ['web'],
    'assets': {
        'web.assets_backend': [
            'manifest_missing_asset/static/src/js/does_not_exist.js',
        ],
    },
}
