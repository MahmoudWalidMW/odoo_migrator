/** @odoo-module **/

import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";

export class CustomBadgeField extends Component {
    static template = "custom_mod.CustomBadgeField";
}

registry.category("fields").add("custom_badge", CustomBadgeField);
