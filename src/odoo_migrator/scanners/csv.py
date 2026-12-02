"""CSV scanner for Odoo security/data files (e.g. ir.model.access.csv)."""

import csv
import io

from .models import Observation, ResolutionCertainty, SourceSpan, normalized


_REMOVED_ODOO19_MODEL_XMLIDS = {
    "stock_account.model_stock_valuation_layer": "stock.valuation.layer",
    "model_stock_valuation_layer": "stock.valuation.layer",
    "uom.model_uom_category": "uom.category",
    "model_uom_category": "uom.category",
}


class CsvScanner:
    """Scan Odoo CSV data files for duplicate external XML IDs and removed model references."""

    @staticmethod
    def scan_text(text: str, module: str, file: str, scope: str = "runtime") -> list[Observation]:
        observations: list[Observation] = []
        reader = csv.reader(io.StringIO(text))
        try:
            header = next(reader)
        except StopIteration:
            return []
        if not header or header[0].strip() != "id":
            return []

        model_col_idx = next((idx for idx, col in enumerate(header) if col.strip() == "model_id:id"), None)
        seen: dict[tuple[str, str], int] = {}
        for line_no, row in enumerate(reader, start=2):
            if not row:
                continue
            if model_col_idx is not None and model_col_idx < len(row):
                model_xmlid = row[model_col_idx].strip()
                if model_xmlid in _REMOVED_ODOO19_MODEL_XMLIDS:
                    observations.append(
                        Observation(
                            "CSV_REMOVED_MODEL_REF",
                            module,
                            file,
                            scope,
                            {
                                "model_xmlid": model_xmlid,
                                "model_name": _REMOVED_ODOO19_MODEL_XMLIDS[model_xmlid],
                                "xmlid": row[0].strip(),
                            },
                            SourceSpan(line_no, 0),
                            {},
                            ResolutionCertainty.KNOWN,
                            "csv",
                        )
                    )
            raw_id = row[0].strip()
            if not raw_id:
                continue
            if "." in raw_id:
                mod, name = raw_id.split(".", 1)
            else:
                mod, name = module, raw_id
            key = (mod, name)
            if key in seen:
                observations.append(
                    Observation(
                        "CSV_DUPLICATE_XMLID",
                        module,
                        file,
                        scope,
                        {
                            "xmlid": raw_id,
                            "normalized_xmlid": f"{mod}.{name}",
                            "first_line": seen[key],
                            "duplicate_line": line_no,
                        },
                        SourceSpan(line_no, 0),
                        {},
                        ResolutionCertainty.KNOWN,
                        "csv",
                    )
                )
            else:
                seen[key] = line_no
        return normalized(observations)
