// odoo.define("fake")
const text = "require('fake')";
/*
odoo.define("fake")
*/
odoo.define("real", function (require) { require("web.core"); return Widget.extend({}); });
import { x } from "@web/x";
publicWidget.registry.x = {};
