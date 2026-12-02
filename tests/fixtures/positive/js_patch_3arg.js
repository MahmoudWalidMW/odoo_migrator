/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { FormController } from "@web/views/form/form_controller";

patch(FormController.prototype, "custom_mod.FormController", {
    setup() {
        super.setup(...arguments);
    },
});
