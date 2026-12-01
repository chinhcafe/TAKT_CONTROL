"""Import / export of a line file at the hub. Writes go through HubStore, so paired stations pull the
result exactly like an edit made on the line manager screen."""

from __future__ import annotations

from ..linefile.model import WARNING, Issue, LineDoc, LineFileError
from ..linefile.plan import Plan, hub_doc, plan_hub
from ..service.controller import PlanChanged
from .store import HubStore, UnknownLine


def target_line(doc: LineDoc, line_id: str | None) -> str:
    """The line an import acts on: the one chosen on screen, else the one named in the file."""
    chosen = line_id or doc.line_id
    if not chosen:
        raise LineFileError([Issue("line_id_required")])
    return chosen


def _line_or_none(store: HubStore, line_id: str) -> dict | None:
    try:
        return store.get_line(line_id)
    except UnknownLine:
        return None


def preview(store: HubStore, doc: LineDoc, line_id: str) -> tuple[Plan, bool]:
    """(plan, the line would be created)."""
    line = _line_or_none(store, line_id)
    plan = plan_hub(doc, line)
    if doc.line_id and doc.line_id != line_id:  # a copied file that was not edited, or the wrong line on screen
        plan.notices.insert(0, Issue("line_id_differs", detail=f"{doc.line_id} / {line_id}", level=WARNING))
    return plan, line is None


def apply(store: HubStore, doc: LineDoc, line_id: str, expect_digest: str) -> Plan:
    with store.db.transaction():  # all or nothing; the store methods join this transaction
        plan, create = preview(store, doc, line_id)
        if plan.digest != expect_digest:
            raise PlanChanged("the line changed after the preview")
        if create:
            store.create_line(line_id, plan.hub_line.get("name") or line_id, plan.hub_line.get("mode") or "flow")
        elif plan.hub_line:
            store.update_line(line_id, plan.hub_line.get("name"), plan.hub_line.get("mode"))
        if plan.hub_config:
            store.set_config(line_id, plan.hub_config)
    return plan


def export(store: HubStore, line_id: str) -> LineDoc:
    return hub_doc(store.get_line(line_id))
