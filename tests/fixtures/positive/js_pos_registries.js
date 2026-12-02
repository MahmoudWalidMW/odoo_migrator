/** @odoo-module **/
import Registries from "point_of_sale.Registries";
import ProductScreen from "point_of_sale.ProductScreen";

const CustomProductScreen = (ProductScreen) => class extends ProductScreen {};
Registries.Component.extend(ProductScreen, CustomProductScreen);
