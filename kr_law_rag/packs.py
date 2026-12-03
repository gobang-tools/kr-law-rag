from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACK_ROOT = PROJECT_ROOT / "packs"
PUBLIC_PACK_FIELDS = ("id", "name", "label", "synthetic", "kind", "workflow", "revision", "status", "scope", "reference_packs", "affiliation", "local_only", "default_affiliation")
PUBLIC_FORM_FIELDS = (
    "kind", "title", "revision", "required_fields", "field_labels", "required_attachments",
    "source_ids", "source_field_map", "required_when",
)
PUBLIC_SOURCE_FIELDS = (
    "id", "pack_id", "title", "version", "effective_from", "effective_to",
    "approval_status", "rights_status", "scope", "clause", "page", "quote", "conflict_group", "source_kind", "attachment_url", "note",
)


REFERENCE_KINDS = frozenset({"public_law", "institution_rule"})
REFERENCE_SOURCE_KINDS = frozenset({"PUBLIC_LAW", "INSTITUTION_RULE"})


def is_reference_pack(pack: dict[str, Any] | None) -> bool:
    """A citation-only pack: a 법제처 statute or a local institution rule (never a workflow)."""
    return bool(pack) and pack.get("kind") in REFERENCE_KINDS


def is_reference_source(source: dict[str, Any] | None) -> bool:
    return bool(source) and source.get("source_kind") in REFERENCE_SOURCE_KINDS


def _read_pack(manifest_path: Path, local: bool = False) -> dict[str, Any]:
    pack = json.loads(manifest_path.read_text(encoding="utf-8"))
    sources_path = manifest_path.parent / "sources.json"
    forms_path = manifest_path.parent / "forms.json"
    pack["sources"] = json.loads(sources_path.read_text(encoding="utf-8"))
    pack["forms"] = json.loads(forms_path.read_text(encoding="utf-8"))
    for form in pack["forms"]:
        labels = form.get("required_attachments", [])
        if (
            not isinstance(labels, list)
            or any(not isinstance(label, str) or not label.strip() or label != label.strip() for label in labels)
            or len(labels) != len(set(labels))
        ):
            raise ValueError(f"invalid required_attachments: {forms_path}")
    if pack.get("kind") == "institution_rule":
        raise ValueError(f"institution_rule packs are excluded in kr-law-rag: {manifest_path}")
    if pack.get("synthetic") is False:
        # Only a provenance-bearing public statute may be non-synthetic, and
        # it is a citation reference, never a workflow pack.
        from kr_law_rag.public_law import validate_public_law_pack
        validate_public_law_pack(pack, manifest_path.parent)
    elif not pack.get("synthetic"):
        raise ValueError(f"demo pack must be explicitly synthetic: {manifest_path}")
    else:
        pack.setdefault("kind", "agency")
    from kr_law_rag.semantic import load_pack_index
    context = os.getenv("KR_LAW_RAG_INDEX_CONTEXT", "").strip() == "1"
    chapters_path = manifest_path.parent / "chapters.json"
    if context and chapters_path.is_file():  # with the setting off, nothing reads chapter data
        try:
            pack["chapters"] = json.loads(chapters_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    try:
        pack["semantic_index"] = load_pack_index(manifest_path.parent, pack["sources"], pack.get("chapters"),
                                                 context=context)
    except ValueError as error:
        if not local:
            raise
        # A stale local index: search this rule by words until it is rebuilt.
        pack["semantic_index"] = None
        pack["_index_problem"] = str(error)
    references = pack.get("reference_packs", [])
    if not isinstance(references, list) or any(not isinstance(item, str) for item in references):
        raise ValueError(f"invalid reference_packs: {manifest_path}")
    return pack


def load_packs(root: Path | None = None) -> dict[str, dict[str, Any]]:
    packs: dict[str, dict[str, Any]] = {}
    for manifest_path in sorted((root or PACK_ROOT).glob("*/pack.json")):
        pack = _read_pack(manifest_path)
        if pack["id"] in packs:
            raise ValueError(f"duplicate pack id: {pack['id']}")
        packs[pack["id"]] = pack
    # 법제처 official short names (scripts/build_short_names.py): people name statutes this way.
    short_names_path = (root or PACK_ROOT) / "short_names.json"
    if short_names_path.is_file():
        for pack_id, name in json.loads(short_names_path.read_text(encoding="utf-8")).items():
            if pack_id in packs:
                packs[pack_id]["short_name"] = name
    for pack in packs.values():
        for reference in pack.get("reference_packs", []):
            if packs.get(reference, {}).get("kind") != "public_law":
                raise ValueError(f"reference_packs may only name public_law packs: {pack['id']} -> {reference}")
    return packs


def load_local_packs(root: Path, base: dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Merge this computer's institution-rule packs (and their affiliation) into ``base``.

    A broken local pack is dropped with a problem note, never fatal: with the folder absent or
    empty the result equals ``base``. Local packs may not replace a repository pack.
    """
    merged = dict(base)
    problems: list[str] = []
    if not root.is_dir():
        return merged, problems
    local: dict[str, dict[str, Any]] = {}
    for manifest_path in sorted(root.glob("*/pack.json")):
        try:
            pack = _read_pack(manifest_path, local=True)
            if not isinstance(pack.get("id"), str) or not pack["id"].strip():
                raise ValueError("pack id missing")
        except Exception as error:  # a local file must never stop the app
            problems.append(f"{manifest_path.parent.name}: {type(error).__name__}: {error}")
            continue
        if pack.get("_index_problem"):
            problems.append(f"{pack['id']}: index ignored ({pack.pop('_index_problem')})")
        is_rule = pack.get("kind") == "institution_rule"
        is_affiliation = pack.get("kind") == "agency" and pack.get("synthetic") is True and pack.get("local_only") is True
        if not (is_rule or is_affiliation):
            problems.append(f"{pack['id']}: local packs must be institution_rule or a local_only affiliation")
        elif pack["id"] in merged or pack["id"] in local:
            problems.append(f"{pack['id']}: id already registered")
        else:
            local[pack["id"]] = pack
    for pack in local.values():
        kept = []
        for reference in pack.get("reference_packs", []):
            target = local.get(reference) or merged.get(reference)
            if is_reference_pack(target):
                kept.append(reference)
            else:
                problems.append(f"{pack['id']}: reference {reference} not available")
        pack["reference_packs"] = kept
    merged.update(local)
    return merged, problems


def is_workflow_pack(pack: dict[str, Any]) -> bool:
    return not is_reference_pack(pack)


def drop_mismatched_local_indexes(packs: dict[str, dict[str, Any]]) -> list[str]:
    """A local index built with another model or size would switch semantic search off for every pack."""
    base = {(index["model"].removesuffix(":latest"), index["dim"]) for pack in packs.values()
            if pack.get("kind") != "institution_rule" and (index := pack.get("semantic_index"))}
    dropped = []
    for pack_id, pack in packs.items():
        index = pack.get("semantic_index")
        if pack.get("kind") == "institution_rule" and index and base and \
                (index["model"].removesuffix(":latest"), index["dim"]) not in base:
            pack["semantic_index"] = None
            dropped.append(pack_id)
    return dropped


def public_pack(pack: dict[str, Any]) -> dict[str, Any]:
    result = {key: pack[key] for key in PUBLIC_PACK_FIELDS if key in pack}
    result["workflow_pack"] = is_workflow_pack(pack)
    if is_reference_pack(pack):
        result["provenance"] = dict(pack["provenance"])
    return result


def public_form(form: dict[str, Any]) -> dict[str, Any]:
    result = {key: form[key] for key in PUBLIC_FORM_FIELDS if key in form}
    definitions = form.get("scope_fields")
    if isinstance(definitions, dict):
        result["scope_fields"] = {
            dimension: {key: config[key] for key in ("field", "label") if isinstance(config.get(key), str)}
            for dimension, config in definitions.items()
            if isinstance(dimension, str) and isinstance(config, dict)
        }
    return result


def public_source(source: dict[str, Any], scope_fields: set[str] | None = None) -> dict[str, Any]:
    """Project a source to the citation metadata that may leave the app."""
    from kr_law_rag.annex_tables import public_reference_table
    result = {key: source[key] for key in PUBLIC_SOURCE_FIELDS if key in source}
    if isinstance(source.get("reference_table"), dict):
        result["reference_table"] = public_reference_table(source["reference_table"])
    applies_to = source.get("applies_to")
    if isinstance(applies_to, dict):
        result["applies_to"] = {
            key: value for key, value in applies_to.items()
            if key in (scope_fields or set()) and isinstance(value, str)
        }
    return result


def get_form(pack: dict[str, Any], kind: str) -> dict[str, Any] | None:
    return next((form for form in pack["forms"] if form["kind"] == kind), None)
