"""Target source XML indexer for XML IDs and Views using strict parsing."""

from pathlib import Path
from typing import Any
import lxml.etree as etree

from odoo_migrator.target_index.models import (
    SourceOrigin,
    TargetLocation,
    TargetViewInfo,
    TargetXmlIdInfo,
)


def normalize_xmlid(raw_id: str, module_name: str) -> str:
    """Ensure an XMLID is fully qualified as 'module.id'."""
    raw = raw_id.strip()
    if "." in raw:
        return raw
    return f"{module_name}.{raw}"


def index_xml_file(
    file_path: Path,
    rel_path: str,
    module_name: str,
    origin: SourceOrigin,
    xmlids: dict[str, TargetXmlIdInfo],
    views: dict[str, TargetViewInfo],
    diagnostics: list[dict[str, Any]],
) -> None:
    """
    Parse an XML file strictly (never using recover=True) and index records, views, and templates.
    """
    try:
        content = file_path.read_bytes()
        # Strictly forbid recover=True
        parser = etree.XMLParser(recover=False, resolve_entities=False)
        tree = etree.fromstring(content, parser=parser)
    except Exception as e:
        diagnostics.append({
            "code": "TARGET_XML_SYNTAX_ERROR",
            "module": module_name,
            "origin": str(origin.value),
            "file": rel_path,
            "message": f"Strict XML parsing failed for {rel_path}: {e}",
        })
        return

    loc = TargetLocation(
        origin=origin,
        module=module_name,
        file_path=rel_path,
        line=0,
    )

    # 1. Process <record> elements
    for rec in tree.xpath(".//record"):
        rec_id = rec.get("id")
        if not rec_id:
            continue
        model = rec.get("model", "")
        full_xmlid = normalize_xmlid(rec_id, module_name)
        line = rec.sourceline or 0

        rec_loc = TargetLocation(
            origin=origin,
            module=module_name,
            file_path=rel_path,
            line=line,
        )

        is_view = (model == "ir.ui.view")
        xmlids[full_xmlid] = TargetXmlIdInfo(
            xmlid=full_xmlid,
            module=module_name,
            name=rec_id,
            model=model,
            location=rec_loc,
            is_view=is_view,
        )

        if is_view:
            view_name = ""
            view_model = ""
            inherit_id = None
            priority = 16
            arch_str = ""

            for field_node in rec.xpath("./field"):
                fname = field_node.get("name")
                if fname == "name":
                    view_name = field_node.text or ""
                elif fname == "model":
                    view_model = field_node.text or ""
                elif fname == "inherit_id":
                    ref = field_node.get("ref")
                    if ref:
                        inherit_id = normalize_xmlid(ref, module_name)
                elif fname == "priority":
                    try:
                        priority = int((field_node.text or "16").strip())
                    except ValueError:
                        priority = 16
                elif fname == "arch":
                    # Serialize the arch content preserving tags
                    inner_elements = list(field_node)
                    if inner_elements:
                        arch_str = "".join(
                            etree.tostring(el, encoding="unicode").strip()
                            for el in inner_elements
                        )
                    else:
                        arch_str = field_node.text or ""

            views[full_xmlid] = TargetViewInfo(
                xmlid=full_xmlid,
                name=view_name,
                model=view_model,
                inherit_id=inherit_id,
                priority=priority,
                arch=arch_str,
                location=rec_loc,
            )

    # 2. Process <template> elements (QWeb views shorthand)
    for tmpl in tree.xpath(".//template"):
        tmpl_id = tmpl.get("id")
        if not tmpl_id:
            continue
        full_xmlid = normalize_xmlid(tmpl_id, module_name)
        line = tmpl.sourceline or 0
        tmpl_loc = TargetLocation(
            origin=origin,
            module=module_name,
            file_path=rel_path,
            line=line,
        )

        xmlids[full_xmlid] = TargetXmlIdInfo(
            xmlid=full_xmlid,
            module=module_name,
            name=tmpl_id,
            model="ir.ui.view",
            location=tmpl_loc,
            is_view=True,
        )

        raw_inherit = tmpl.get("inherit_id")
        inherit_id = normalize_xmlid(raw_inherit, module_name) if raw_inherit else None
        arch_str = etree.tostring(tmpl, encoding="unicode").strip()

        views[full_xmlid] = TargetViewInfo(
            xmlid=full_xmlid,
            name=tmpl.get("name", tmpl_id),
            model="ir.ui.view",
            inherit_id=inherit_id,
            priority=16,
            arch=arch_str,
            location=tmpl_loc,
        )

    # 3. Process <menuitem> elements
    for menu in tree.xpath(".//menuitem"):
        menu_id = menu.get("id")
        if not menu_id:
            continue
        full_xmlid = normalize_xmlid(menu_id, module_name)
        xmlids[full_xmlid] = TargetXmlIdInfo(
            xmlid=full_xmlid,
            module=module_name,
            name=menu_id,
            model="ir.ui.menu",
            location=TargetLocation(
                origin=origin,
                module=module_name,
                file_path=rel_path,
                line=menu.sourceline or 0,
            ),
            is_view=False,
        )
