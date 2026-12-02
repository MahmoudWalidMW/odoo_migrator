/** @odoo-module **/
import { useService } from "@web/core/utils/hooks";

export function useMyRpc() {
    return useService("rpc");
}
