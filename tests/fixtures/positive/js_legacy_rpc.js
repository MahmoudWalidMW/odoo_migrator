/** @odoo-module **/
import rpc from "web.rpc";

export async function fetchOrders() {
    return rpc.query({ model: "sale.order", method: "search_read", args: [[]] });
}
