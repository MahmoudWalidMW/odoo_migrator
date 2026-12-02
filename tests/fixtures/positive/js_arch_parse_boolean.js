/** @odoo-module **/

import { archParseBoolean } from "@web/views/utils";

export function extractCustomOptions(attrs) {
    return {
        readonly: archParseBoolean(attrs.readonly),
    };
}
