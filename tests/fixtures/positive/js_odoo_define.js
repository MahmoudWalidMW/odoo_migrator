odoo.define('custom_module.widget', function (require) {
    'use strict';

    var Widget = require('web.Widget');

    return Widget.extend({
        init: function () {
            this._super.apply(this, arguments);
        }
    });
});
