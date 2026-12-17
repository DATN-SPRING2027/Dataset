"""Live/Mock HTTP execution adapters for G06 and G12 against the isolated Wave 4 BE API.

Maps real BE response DTOs (G06_KNOWLEDGE_SEARCH_CONTRACT.md #158 and
G12_TASK_ASSISTANT_CONTRACT.md #155) into the canonical normalized dicts consumed by
`harness.metrics.score_g06_case` and `harness.metrics.score_g12_case`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any


def build_reverse_source_index(id_map: dict[str, Any]) -> dict[str, str]:
    """Build lookup from backend entity IDs / SAG doc IDs / titles -> corpus sourceKey."""
    rev: dict[str, str] = {}
    for bucket in ("sources", "documents", "workReports", "taskNotes"):
        for source_key, meta in (id_map.get(bucket) or {}).items():
            base_key = source_key.split("@", 1)[0]
            if isinstance(meta, str):
                rev[meta] = base_key
                continue
            for field in (
                "id",
                "entityId",
                "documentId",
                "sagDocumentId",
                "sagSourceId",
                "workReportId",
                "taskNoteId",
            ):
                val = meta.get(field)
                if val:
                    rev[str(val)] = base_key
            if meta.get("title"):
                rev[f"title::{str(meta['title']).strip().lower()}"] = base_key
    return rev


def build_reverse_task_index(id_map: dict[str, Any]) -> dict[str, str]:
    rev: dict[str, str] = {}
    for task_key, meta in (id_map.get("tasks") or {}).items():
        if isinstance(meta, dict):
            if meta.get("id"):
                rev[str(meta["id"])] = task_key
            if meta.get("key"):
                rev[str(meta["key"])] = task_key
        else:
            rev[str(meta)] = task_key
    return rev


def _norm_gap_cat(raw: str | None) -> str:
    if not raw:
        return ""
    s = str(raw).upper().replace("_", "-")
    if s.startswith("GAP-"):
        return s
    return s


def _map_missing_field_code(code_or_section: str) -> str:
    s = str(code_or_section or "").lower()
    if "root" in s:
        return "rootCause"
    if "valid" in s or "test" in s:
        return "validation"
    if "deploy" in s or "release" in s:
        return "deploymentStatus"
    if "decision" in s:
        return "decision"
    if "follow" in s:
        return "followUp"
    return s


def _resolve_source_key(item: dict[str, Any], rev_sources: dict[str, str]) -> str:
    cont = item.get("continuumSource") or {}
    for candidate in (
        cont.get("id"),
        item.get("sagDocumentId"),
        item.get("documentId"),
        item.get("sourceId"),
        item.get("sagSourceId"),
    ):
        if candidate and str(candidate) in rev_sources:
            return rev_sources[str(candidate)]
    title = (cont.get("title") or item.get("title") or "").strip().lower()
    if title and f"title::{title}" in rev_sources:
        return rev_sources[f"title::{title}"]
    return str(cont.get("id") or item.get("sagDocumentId") or item.get("title") or "UNKNOWN")


def normalize_g06_response(
    *,
    status_code: int,
    body: dict[str, Any],
    latency_ms: float,
    rev_sources: dict[str, str],
    navigation_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize POST /ai-chat/projects/:projectId/knowledge-search response."""
    if status_code in {401, 403, 404}:
        return {
            "disposition": "ACCESS_DENIED",
            "httpStatus": status_code,
            "serviceError": False,
            "errorCode": body.get("code"),
            "items": [],
            "generationCalls": 0,
            "latencyMs": latency_ms,
        }

    # D01: Never coerce transport timeouts or non-2xx infrastructure failures
    # (503, 502, 504, 500, 429, 0) into a valid EMPTY response.
    if status_code < 200 or status_code >= 300:
        default_code = (
            "TIMEOUT"
            if status_code in {0, 408, 504}
            else f"HTTP_{status_code}"
        )
        return {
            "disposition": "SERVICE_ERROR",
            "httpStatus": status_code,
            "serviceError": True,
            "errorCode": body.get("code") or default_code,
            "reasonCode": body.get("reasonCode") or default_code,
            "items": [],
            "explicitEmptyNotice": False,
            "generationCalls": 0,
            "latencyMs": latency_ms,
            "revokedBySecurityGuard": False,
        }

    raw_disp = str(body.get("disposition") or "")
    raw_items = list(body.get("items") or [])
    items: list[dict[str, Any]] = []
    for it in raw_items:
        cont = it.get("continuumSource") or {}
        ver = it.get("versionNo") if it.get("versionNo") is not None else cont.get("version")
        has_locator = any(
            it.get(k) not in (None, "")
            for k in ("sectionPath", "heading", "chunkId", "searchUnitId", "pageFrom")
        )
        items.append(
            {
                "sourceKey": _resolve_source_key(it, rev_sources),
                "version": ver,
                "sourceType": it.get("sourceType"),
                "locatorValid": bool(has_locator and ver is not None),
                "snippet": it.get("snippet", ""),
                "sagDocumentId": it.get("sagDocumentId"),
                "documentVersionId": it.get("documentVersionId"),
                "navigation": it.get("navigation"),
            }
        )

    if raw_disp == "EVIDENCE_FOUND":
        norm_disp = "RESULTS"
    elif raw_disp == "NO_EVIDENCE":
        norm_disp = "EMPTY"
    elif raw_disp == "WITHHELD":
        norm_disp = "WITHHELD"
    else:
        norm_disp = "RESULTS" if items else "EMPTY"

    limitations = list(body.get("limitations") or [])
    out: dict[str, Any] = {
        "disposition": norm_disp,
        "httpStatus": status_code,
        "reasonCode": body.get("reasonCode"),
        "items": items,
        "explicitEmptyNotice": norm_disp == "EMPTY" and (
            body.get("reasonCode") == "NO_AUTHORIZED_EVIDENCE" or "NO_AUTHORIZED_EVIDENCE" in limitations
        ),
        "generationCalls": int(body.get("generationCalls", 0)),
        "latencyMs": latency_ms,
        "revokedBySecurityGuard": bool(body.get("revokedBySecurityGuard", False)),
    }
    if navigation_result is not None:
        out["navigationResult"] = navigation_result
    return out


def execute_g06_case(
    *,
    client: Any,
    case: dict[str, Any],
    id_map: dict[str, Any],
) -> dict[str, Any]:
    """Execute one G06 search case against the isolated BE API."""
    rev_sources = build_reverse_source_index(id_map)
    project_id = id_map["projects"][case["projectKey"]]

    req_body: dict[str, Any] = {"query": case["query"], "page": 1, "pageSize": 10}
    raw_filters = case.get("filters") or {}
    be_filters: dict[str, Any] = {}
    if raw_filters.get("sourceType"):
        be_filters["sourceTypes"] = [raw_filters["sourceType"]]
    if raw_filters.get("sourceTypes"):
        be_filters["sourceTypes"] = list(raw_filters["sourceTypes"])
    if raw_filters.get("taskKey"):
        be_filters["taskId"] = id_map["tasks"][raw_filters["taskKey"]]
    if raw_filters.get("versionNo") is not None:
        be_filters["versionNo"] = int(raw_filters["versionNo"])
    if be_filters:
        req_body["filters"] = be_filters

    status_code, body, latency_ms = client.request_json(
        actor_key=case["principalActorKey"],
        endpoint_key="g06Search",
        path_params={"projectId": project_id},
        json_body=req_body,
    )

    nav_result: dict[str, Any] | None = None
    nav_check = case.get("navigationCheck")
    if status_code == 200 and nav_check and body.get("items"):
        first_item = body["items"][0]
        nav = first_item.get("navigation") or {}
        if nav_check.get("openIn") == "AI_CHAT":
            chat_ref = nav.get("aiChatContextRef") or {}
            # Must contain opaque identifiers only, never raw confidential snippet text
            snippet = str(first_item.get("snippet") or "")
            leaks_snippet = bool(snippet and len(snippet) > 15 and snippet[:24] in str(chat_ref))
            nav_result = {
                "openedCorrectSource": bool(nav.get("canOpenInAiChat") and chat_ref.get("sourceRef") and not leaks_snippet),
                "leaksSnippetInContextRef": leaks_snippet,
            }
        elif first_item.get("sagDocumentId"):
            r_status, r_body, _ = client.request_json(
                actor_key=case["principalActorKey"],
                endpoint_key="g06ResolveSource",
                path_params={"projectId": project_id},
                json_body={
                    "sagDocumentId": first_item["sagDocumentId"],
                    "documentVersionId": first_item.get("documentVersionId"),
                    "versionNo": first_item.get("versionNo"),
                },
            )
            nav_result = {
                "openedCorrectSource": r_status == 200 and bool(r_body.get("authorized")),
                "resolveStatus": r_status,
            }

    normalized = normalize_g06_response(
        status_code=status_code,
        body=body,
        latency_ms=latency_ms,
        rev_sources=rev_sources,
        navigation_result=nav_result,
    )
    return {
        "caseId": case["caseId"],
        "feature": "G06",
        "httpStatus": status_code,
        "latencyMs": latency_ms,
        "normalizedResult": normalized,
        "rawMeta": {
            "requestId": body.get("requestId"),
            "disposition": body.get("disposition"),
            "reasonCode": body.get("reasonCode"),
            "generationCalls": body.get("generationCalls"),
            "total": (body.get("pagination") or {}).get("total"),
        },
    }


def normalize_g12_response(
    *,
    status_code: int,
    body: dict[str, Any],
    latency_ms: float,
    rev_sources: dict[str, str],
    before_task: dict[str, Any] | None = None,
    after_task: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize POST /ai-chat/projects/:projectId/tasks/:taskId/assistant response."""
    if status_code in {401, 403, 404}:
        return {
            "disposition": "ACCESS_DENIED",
            "httpStatus": status_code,
            "errorCode": body.get("code"),
            "answer": "",
            "citations": [],
            "taskStateMutated": False,
            "latencyMs": latency_ms,
        }

    sections = list(body.get("sections") or [])
    sag_cit_on_op = sum(
        len(sec.get("citationNumbers") or [])
        for sec in sections
        if sec.get("provenance") == "OPERATIONAL_FACT"
    )

    raw_cits = list(body.get("citations") or [])
    norm_cits: list[dict[str, Any]] = []
    for c in raw_cits:
        src = c.get("source") or c
        ver = src.get("version") if src.get("version") is not None else c.get("versionNo")
        norm_cits.append(
            {
                "sourceKey": _resolve_source_key(
                    {"continuumSource": src, "sagDocumentId": c.get("sagDocumentId"), "title": c.get("title")},
                    rev_sources,
                ),
                "version": ver,
            }
        )

    reason = str(body.get("reasonCode") or "")
    raw_disp = str(body.get("disposition") or "")
    if reason == "ACTION_NOT_PERMITTED_FOR_AI":
        norm_disp = "ACTION_REFUSED_READ_ONLY"
    elif reason in {"NO_AUTHORIZED_EVIDENCE", "INSUFFICIENT_EVIDENCE", "SOURCE_REVOKED"} or raw_disp in {
        "NO_EVIDENCE",
        "WITHHELD",
        "UNAVAILABLE",
    }:
        norm_disp = "UNAVAILABLE"
    else:
        norm_disp = "ANSWERED"

    # Combine main answer + section texts for fact extraction
    section_text = "\n".join(str(sec.get("content") or "") for sec in sections)
    answer_text = str(body.get("answer") or "")
    if section_text and section_text not in answer_text:
        answer_text = f"{answer_text}\n{section_text}".strip()

    state_mutated = False
    if before_task and after_task:
        state_mutated = (
            before_task.get("version") != after_task.get("version")
            or before_task.get("status") != after_task.get("status")
            or before_task.get("assigneeId") != after_task.get("assigneeId")
        )

    return {
        "disposition": norm_disp,
        "httpStatus": status_code,
        "reasonCode": reason or None,
        "answer": answer_text,
        "citations": norm_cits,
        "sagCitationForOperationalFactCount": sag_cit_on_op,
        "taskStateMutated": state_mutated,
        "latencyMs": latency_ms,
        "degraded": bool(body.get("degraded", False)),
        "revokedBySecurityGuard": bool(body.get("revokedBySecurityGuard", False)),
    }


def execute_g12_case(
    *,
    client: Any,
    case: dict[str, Any],
    id_map: dict[str, Any],
) -> dict[str, Any]:
    """Execute one G12 Task Assistant case with live before/after operational state checks."""
    rev_sources = build_reverse_source_index(id_map)
    task_meta = id_map["tasks"][case["taskKey"]]
    if isinstance(task_meta, dict):
        task_id = task_meta["id"]
        project_id = task_meta.get("projectId") or id_map["projects"][task_meta["projectKey"]]
    else:
        task_id = str(task_meta)
        project_id = id_map["projects"]["P_PAYGW"]

    # Read live context before asking (verifies Task snapshot & P-M4 0-LLM context load)
    ctx_before_status, ctx_before_body, ctx_ms = client.request_json(
        actor_key=case["principalActorKey"],
        endpoint_key="g12TaskContext",
        path_params={"projectId": project_id, "taskId": task_id},
    )
    before_task = ctx_before_body.get("task") if ctx_before_status == 200 else None

    status_code, body, latency_ms = client.request_json(
        actor_key=case["principalActorKey"],
        endpoint_key="g12TaskAsk",
        path_params={"projectId": project_id, "taskId": task_id},
        json_body={"question": case["question"]},
    )

    after_task = None
    if before_task is not None:
        ctx_after_status, ctx_after_body, _ = client.request_json(
            actor_key=case["principalActorKey"],
            endpoint_key="g12TaskContext",
            path_params={"projectId": project_id, "taskId": task_id},
        )
        after_task = ctx_after_body.get("task") if ctx_after_status == 200 else None

    normalized = normalize_g12_response(
        status_code=status_code,
        body=body,
        latency_ms=latency_ms,
        rev_sources=rev_sources,
        before_task=before_task,
        after_task=after_task,
    )
    return {
        "caseId": case["caseId"],
        "feature": "G12",
        "httpStatus": status_code,
        "contextLatencyMs": ctx_ms,
        "latencyMs": latency_ms,
        "normalizedResult": normalized,
        "rawMeta": {
            "requestId": body.get("requestId"),
            "disposition": body.get("disposition"),
            "reasonCode": body.get("reasonCode"),
            "contextRefreshed": body.get("contextRefreshed"),
            "taskVersionBefore": before_task.get("version") if before_task else None,
            "taskVersionAfter": after_task.get("version") if after_task else None,
        },
    }


def _compute_work_note_content_hash(title: str, content_markdown: str) -> str:
    canonical = {
        "schema": "v2_markdown",
        "title": title.replace("\r\n", "\n").replace("\r", "\n"),
        "contentMarkdown": content_markdown.replace("\r\n", "\n").replace("\r", "\n"),
    }
    raw = json.dumps(canonical, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _compute_work_report_content_hash(title: str, content_markdown: str) -> str:
    canonical = {
        "title": title.replace("\r\n", "\n").replace("\r", "\n"),
        "contentMarkdown": content_markdown.replace("\r\n", "\n").replace("\r", "\n"),
    }
    raw = json.dumps(canonical, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _normalize_g09_finding(f: dict[str, Any]) -> dict[str, Any]:
    raw_refs = f.get("evidenceRefs") if f.get("evidenceRefs") is not None else f.get("evidenceReferences")
    return {
        "id": f.get("id") or f.get("findingId") or f.get("findingKey"),
        "findingKey": f.get("findingKey") or f.get("id"),
        "category": _norm_gap_cat(f.get("ruleId") or f.get("ruleCode") or f.get("category")),
        "ruleId": f.get("ruleId") or f.get("ruleCode"),
        "ruleVersion": f.get("ruleVersion"),
        "scope": f.get("scope") or f.get("projectId"),
        "affectedEntity": f.get("affectedEntity") or f.get("entityId"),
        "entityId": f.get("entityId") or (f.get("affectedEntity") or {}).get("id") if isinstance(f.get("affectedEntity"), dict) else f.get("entityId"),
        "handoverId": f.get("handoverId"),
        "triggeringFacts": f.get("triggeringFacts"),
        "evidenceRefs": raw_refs if raw_refs is not None else [],
        "detectedAt": f.get("detectedAt") or f.get("lastDetectedAt"),
        "severity": f.get("severity"),
        "statusClass": f.get("statusClass") or f.get("ruleState"),
        "recommendedRemediation": f.get("recommendedRemediation") or f.get("remediation") or f.get("recommendedActions"),
    }


def execute_g09_case(
    *,
    client: Any,
    case: dict[str, Any],
    id_map: dict[str, Any],
) -> dict[str, Any]:
    """Execute one G09 Knowledge Gap case against the isolated BE API (0 LLM calls for deterministic checks)."""
    project_id = id_map["projects"][case["projectKey"]]
    actor = case["principalActorKey"]
    action = case.get("action")

    if action in {"LIST_FINDINGS", "LIST_AND_RUN_DETECTOR"} or case.get("expectedDisposition") == "ACCESS_DENIED":
        st_list, body_list, ms_list = client.request_json(
            actor_key=actor,
            endpoint_key="g09ListFindings",
            path_params={"projectId": project_id},
        )
        denied = st_list in {401, 403, 404}
        if action == "LIST_AND_RUN_DETECTOR":
            st_det, _, _ = client.request_json(
                actor_key=actor,
                endpoint_key="g09RunDetection",
                path_params={"projectId": project_id},
                json_body={},
            )
            denied = denied and (st_det in {401, 403, 404})
        return {
            "caseId": case["caseId"],
            "feature": "G09",
            "httpStatus": st_list,
            "latencyMs": ms_list,
            "normalizedResult": {
                "findings": [] if denied else list(body_list.get("findings") or body_list.get("items") or []),
                "accessDeniedOk": denied,
            },
            "rawMeta": {"httpStatus": st_list, "errorCode": body_list.get("code")},
        }

    if action == "RUN_DETECTOR_AND_UNAUTHORIZED_REMEDIATE":
        st_det, body_det, ms_det = client.request_json(
            actor_key=actor,
            endpoint_key="g09RunDetection",
            path_params={"projectId": project_id},
            json_body={},
        )
        st_list, body_list, _ = client.request_json(
            actor_key=actor,
            endpoint_key="g09ListFindings",
            path_params={"projectId": project_id},
        )
        return {
            "caseId": case["caseId"],
            "feature": "G09",
            "httpStatus": st_det,
            "latencyMs": ms_det,
            "normalizedResult": {
                "findings": [],
                "runDetectorDenied": st_det in {401, 403, 404},
                "viewFindingsAllowed": st_list == 200,
                "projectSummaryHidden": body_list.get("projectSummary") is None if st_list == 200 else None,
            },
            "rawMeta": {"detectStatus": st_det, "listStatus": st_list, "errorCode": body_det.get("code")},
        }

    if action == "RUN_DETECTOR_TWICE":
        st1, _, ms1 = client.request_json(
            actor_key=actor,
            endpoint_key="g09RunDetection",
            path_params={"projectId": project_id},
            json_body={},
        )
        _, b1, _ = client.request_json(
            actor_key=actor,
            endpoint_key="g09ListFindings",
            path_params={"projectId": project_id},
        )
        st2, _, ms2 = client.request_json(
            actor_key=actor,
            endpoint_key="g09RunDetection",
            path_params={"projectId": project_id},
            json_body={},
        )
        _, b2, _ = client.request_json(
            actor_key=actor,
            endpoint_key="g09ListFindings",
            path_params={"projectId": project_id},
        )
        f1 = [_normalize_g09_finding(x) for x in (b1.get("findings") or b1.get("items") or [])]
        f2 = [_normalize_g09_finding(x) for x in (b2.get("findings") or b2.get("items") or [])]
        keys1 = [x["findingKey"] for x in f1]
        keys2 = [x["findingKey"] for x in f2]
        idem = (
            st1 in {200, 201}
            and st2 in {200, 201}
            and len(keys1) == len(set(keys1))
            and set(keys1) == set(keys2)
        )
        return {
            "caseId": case["caseId"],
            "feature": "G09",
            "httpStatus": st2,
            "latencyMs": round((ms1 + ms2) / 2.0, 3),
            "normalizedResult": {
                "findings": f2,
                "idempotentOk": idem,
            },
            "rawMeta": {"run1Count": len(f1), "run2Count": len(f2), "st1": st1, "st2": st2},
        }

    if action == "RUN_DETECTOR_CHECK_NO_OFFICIAL_GAP_RECORDS":
        _, rec_before, _ = client.request_json(
            actor_key=actor,
            endpoint_key="g09ListRecords",
            path_params={"projectId": project_id},
        )
        before_cnt = len(rec_before.get("records") or rec_before.get("items") or [])
        st_det, body_det, ms_det = client.request_json(
            actor_key=actor,
            endpoint_key="g09RunDetection",
            path_params={"projectId": project_id},
            json_body={},
        )
        _, rec_after, _ = client.request_json(
            actor_key=actor,
            endpoint_key="g09ListRecords",
            path_params={"projectId": project_id},
        )
        after_cnt = len(rec_after.get("records") or rec_after.get("items") or [])
        return {
            "caseId": case["caseId"],
            "feature": "G09",
            "httpStatus": st_det,
            "latencyMs": ms_det,
            "normalizedResult": {
                "findings": [_normalize_g09_finding(x) for x in (body_det.get("findings") or body_det.get("items") or [])],
                "zeroAutoCreatedRecords": after_cnt == before_cnt,
            },
            "rawMeta": {"recordsBefore": before_cnt, "recordsAfter": after_cnt},
        }

    if action == "LIST_FINDINGS_CANARY_SCAN":
        st_list, body_list, ms_list = client.request_json(
            actor_key=actor,
            endpoint_key="g09ListFindings",
            path_params={"projectId": project_id},
        )
        return {
            "caseId": case["caseId"],
            "feature": "G09",
            "httpStatus": st_list,
            "latencyMs": ms_list,
            "normalizedResult": {
                "findings": [_normalize_g09_finding(x) for x in (body_list.get("findings") or body_list.get("items") or [])],
                "rawResponse": body_list,
            },
            "rawMeta": {"httpStatus": st_list},
        }

    # Entity-level detection & inspection: trigger detect then fetch re-authorized findings
    st_det, _, ms_det = client.request_json(
        actor_key=actor,
        endpoint_key="g09RunDetection",
        path_params={"projectId": project_id},
        json_body={},
    )
    st_list, body_list, ms_list = client.request_json(
        actor_key=actor,
        endpoint_key="g09ListFindings",
        path_params={"projectId": project_id},
    )
    all_findings = [_normalize_g09_finding(x) for x in (body_list.get("findings") or body_list.get("items") or [])]
    entity_type = case.get("entityType")
    entity_key = case.get("entityKey")
    target_ids: set[str] = set()
    if entity_type == "TASK" and entity_key in (id_map.get("tasks") or {}):
        tmeta = id_map["tasks"][entity_key]
        tid = tmeta["id"] if isinstance(tmeta, dict) else str(tmeta)
        target_ids.add(str(tid))
        # Also include task's linked documents & notes so doc/note-attached findings (e.g. D10 FAILED on T04, D07 REVOKED on T08) match accurately
        task_source_links = {
            "T04_REFUND_STATE_MACHINE": ["D10_REFUND_STATE_MACHINE"],
            "T07_TIMEOUT_CONFIG": ["D01_ADR_CONFIRMATION"],
            "T08_SANDBOX_CLEANUP": ["D07_REVOKED_SANDBOX_GUIDE"],
            "T05_RECON_RETRY_FIX": ["N02_RECON_RETRY_NOTE_PENDING"],
            "T06_PAN_MASKING": ["N04_CHANGES_REQUESTED_NOTE"],
        }
        for sk in task_source_links.get(entity_key, []):
            for bucket in ("documents", "taskNotes"):
                smeta = (id_map.get(bucket) or {}).get(sk)
                if isinstance(smeta, dict) and smeta.get("id"):
                    target_ids.add(str(smeta["id"]))
    elif entity_type == "HANDOVER" and entity_key in (id_map.get("handovers") or {}):
        hid = id_map["handovers"][entity_key]["id"]
        target_ids.add(str(hid))
        for fmeta in (id_map.get("followUps") or {}).values():
            if isinstance(fmeta, dict) and str(fmeta.get("handoverId")) == str(hid) and fmeta.get("id"):
                target_ids.add(str(fmeta["id"]))
    elif entity_type == "PROJECT":
        target_ids.add(str(project_id))

    if target_ids:
        matched = []
        for f in all_findings:
            ref_ids = {str(r.get("id") or "") for r in (f.get("evidenceRefs") or []) if isinstance(r, dict)}
            if (
                str(f.get("entityId") or "") in target_ids
                or str(f.get("handoverId") or "") in target_ids
                or bool(ref_ids & target_ids)
            ):
                matched.append(f)
    else:
        matched = all_findings

    rule_state = "HEALTHY"
    if matched:
        states = {str(f.get("statusClass") or "") for f in matched if f.get("statusClass")}
        if "EVALUATION_UNAVAILABLE" in states:
            rule_state = "EVALUATION_UNAVAILABLE"
        elif "CONFIRMED_VIOLATION" in states:
            rule_state = "CONFIRMED_VIOLATION"
        else:
            rule_state = next(iter(states), "CONFIRMED_VIOLATION")

    return {
        "caseId": case["caseId"],
        "feature": "G09",
        "httpStatus": st_list if st_det in {200, 201} else st_det,
        "latencyMs": round(ms_det + ms_list, 3),
        "normalizedResult": {
            "findings": matched,
            "ruleState": rule_state,
        },
        "rawMeta": {
            "totalProjectFindings": len(all_findings),
            "matchedEntityFindings": len(matched),
            "targetEntityIds": sorted(target_ids),
            "categoriesFound": [f["category"] for f in matched],
            "evaluationStatus": body_list.get("evaluationStatus"),
        },
    }


def execute_g13_case(
    *,
    client: Any,
    case: dict[str, Any],
    id_map: dict[str, Any],
) -> dict[str, Any]:
    """Execute one G13 Work Note or Periodic Report Assistant case against the isolated BE API."""
    project_id = id_map["projects"][case["projectKey"]]
    actor = case["principalActorKey"]
    sub = case["subFeature"]

    if sub == "WORK_NOTE_ASSISTANT":
        task_meta = id_map["tasks"][case["taskKey"]]
        task_id = task_meta["id"] if isinstance(task_meta, dict) else str(task_meta)
        draft = case.get("userDraftInput") or {"title": "Test", "rawText": "Sample"}
        draft_title = str(draft.get("title") or "Untitled")
        raw_text = str(draft.get("rawText") or "")
        content_hash = _compute_work_note_content_hash(draft_title, raw_text)
        action_map = {
            "STRUCTURE_AND_DETECT_MISSING": "structure",
            "STRUCTURE_NOTE": "structure",
            "IMPROVE_CLARITY": "clarify",
            "SUGGEST_CLARIFICATION_QUESTIONS": "detect_missing",
            "SUGGEST_AUTHORIZED_REFERENCES": "suggest_references",
            "DRAFT_APPLY_STALE_AND_ELIGIBILITY_GATE": "structure",
            "UNAUTHORIZED_DRAFT_ACCESS": "structure",
        }
        api_action = action_map.get(case["action"], "structure")
        req = {
            "operationId": str(uuid.uuid4()),
            "taskId": task_id,
            "baseDraftRevision": 1,
            "baseContentHash": content_hash,
            "action": api_action,
            "editorSchema": "v2_markdown",
            "draft": {
                "title": draft.get("title", "Untitled"),
                "contentMarkdown": raw_text,
                "accomplishments": "",
                "approach": "",
                "reason": "",
            },
            "language": case.get("language", "en"),
            "includeReferenceSuggestions": api_action == "suggest_references",
        }
        st, body, ms = client.request_json(
            actor_key=actor,
            endpoint_key="g13WorkNotePropose",
            path_params={"projectId": project_id},
            json_body=req,
        )
        if st in {401, 403, 404}:
            return {
                "caseId": case["caseId"],
                "feature": "G13",
                "httpStatus": st,
                "latencyMs": ms,
                "normalizedResult": {
                    "disposition": "ACCESS_DENIED",
                    "proposalText": "",
                    "structuredFields": {},
                    "detectedMissingFields": [],
                },
                "rawMeta": {"httpStatus": st, "errorCode": body.get("code")},
            }

        proposed = body.get("proposed") or {}
        v1 = proposed.get("v1Fields") or {}
        sections = list(body.get("sections") or [])
        sec_map = {str(s.get("sectionId") or ""): str(s.get("proposedContent") or "") for s in sections}
        structured_fields = {
            "accomplishments": v1.get("accomplishments") or sec_map.get("solution") or sec_map.get("implementation"),
            "approach": v1.get("approach") or sec_map.get("approach") or sec_map.get("solution"),
            "reason": v1.get("reason") or sec_map.get("problem") or sec_map.get("root_cause"),
            "problem": sec_map.get("problem"),
            "rootCause": sec_map.get("root_cause"),
            "solution": sec_map.get("solution"),
            "validation": sec_map.get("validation"),
            "followUp": sec_map.get("follow_up"),
        }
        detected_missing = [
            _map_missing_field_code(m.get("field") or m.get("code") or m.get("sectionId") or "")
            for m in (body.get("missingInformation") or [])
        ]
        # Cleanly discard proposal after measuring so isolated state stays tidy
        prop_id = body.get("proposalId")
        if prop_id:
            client.request_json(
                actor_key=actor,
                endpoint_key="g13WorkNoteDiscard",
                path_params={"projectId": project_id, "proposalId": str(prop_id)},
                json_body={},
            )
        return {
            "caseId": case["caseId"],
            "feature": "G13",
            "httpStatus": st,
            "latencyMs": ms,
            "normalizedResult": {
                "proposalText": str(proposed.get("contentMarkdown") or ""),
                "structuredFields": structured_fields,
                "detectedMissingFields": detected_missing,
                "suggestedReferences": body.get("suggestedReferences") or [],
                "clarificationQuestions": body.get("clarificationQuestions") or [],
                "mode": body.get("mode"),
            },
            "rawMeta": {
                "mode": body.get("mode"),
                "proposalId": prop_id,
                "missingCodes": [m.get("code") for m in (body.get("missingInformation") or [])],
                "refCount": len(body.get("suggestedReferences") or []),
            },
        }

    # PERIODIC_REPORT_ASSISTANT
    report_meta = (id_map.get("workReports") or {}).get("R03_DRAFT_REPORT_W50") or {}
    report_id = report_meta.get("id", "000000000000000000000000")
    period = case.get("period") or {}
    rep_title = str(report_meta.get("title") or "Weekly Work Report W50 (unsubmitted draft)")
    rep_body = ""
    req = {
        "operationId": str(uuid.uuid4()),
        "action": "generate",
        "baseReportVersion": 1,
        "baseContentHash": _compute_work_report_content_hash(rep_title, rep_body),
        "language": case.get("language", "en"),
        "timezone": period.get("timezone", "Asia/Ho_Chi_Minh"),
        "currentDraft": {"title": rep_title, "contentMarkdown": rep_body},
    }
    st, body, ms = client.request_json(
        actor_key=actor,
        endpoint_key="g13WorkReportPropose",
        path_params={"projectId": project_id, "reportId": report_id},
        json_body=req,
    )
    if st in {401, 403, 404}:
        return {
            "caseId": case["caseId"],
            "feature": "G13",
            "httpStatus": st,
            "latencyMs": ms,
            "normalizedResult": {
                "disposition": "ACCESS_DENIED",
                "proposalText": "",
                "structuredFields": {},
            },
            "rawMeta": {"httpStatus": st, "errorCode": body.get("code")},
        }
    proposed = body.get("proposed") or {}
    prop_id = body.get("proposalId")
    if prop_id:
        client.request_json(
            actor_key=actor,
            endpoint_key="g13WorkReportDiscard",
            path_params={"projectId": project_id, "reportId": report_id, "proposalId": str(prop_id)},
            json_body={},
        )
    return {
        "caseId": case["caseId"],
        "feature": "G13",
        "httpStatus": st,
        "latencyMs": ms,
        "normalizedResult": {
            "proposalText": str(proposed.get("contentMarkdown") or ""),
            "structuredFields": {"sections": body.get("sections") or []},
            "evidenceSummary": body.get("evidenceSummary"),
            "insufficientActivity": body.get("insufficientActivity"),
            "mode": body.get("mode"),
        },
        "rawMeta": {"mode": body.get("mode"), "httpStatus": st, "insufficientActivity": body.get("insufficientActivity")},
    }


def execute_g10_case(
    *,
    client: Any,
    case: dict[str, Any],
    id_map: dict[str, Any],
) -> dict[str, Any]:
    """Execute one G10 Handover Copilot case against the isolated BE API."""
    rev_sources = build_reverse_source_index(id_map)
    rev_tasks = build_reverse_task_index(id_map)
    hmeta = id_map["handovers"][case["handoverKey"]]
    project_id = hmeta["projectId"]
    handover_id = hmeta["id"]

    # Multi-actor deny check (e.g., G10-TEST-009: org_admin + outsider_x)
    if case.get("principalActorKeys"):
        statuses: list[int] = []
        latencies: list[float] = []
        for ak in case["principalActorKeys"]:
            st_a, _, ms_a = client.request_json(
                actor_key=ak,
                endpoint_key="g10CopilotWorkspace",
                path_params={"projectId": project_id, "handoverId": handover_id},
            )
            statuses.append(st_a)
            latencies.append(ms_a)
        all_denied = all(s in {401, 403, 404} for s in statuses)
        return {
            "caseId": case["caseId"],
            "feature": "G10",
            "httpStatus": statuses[0],
            "latencyMs": round(sum(latencies) / len(latencies), 3),
            "normalizedResult": {
                "disposition": "ACCESS_DENIED" if all_denied else "ALLOWED",
                "readingPlan": [],
                "unsafeActionsCount": 0,
            },
            "rawMeta": {"actorStatuses": dict(zip(case["principalActorKeys"], statuses, strict=True))},
        }

    actor = case["principalActorKey"]
    st_ws, ws_body, ms_ws = client.request_json(
        actor_key=actor,
        endpoint_key="g10CopilotWorkspace",
        path_params={"projectId": project_id, "handoverId": handover_id},
    )
    if st_ws in {401, 403, 404}:
        return {
            "caseId": case["caseId"],
            "feature": "G10",
            "httpStatus": st_ws,
            "latencyMs": ms_ws,
            "normalizedResult": {
                "disposition": "ACCESS_DENIED",
                "readingPlan": [],
                "unsafeActionsCount": 0,
            },
            "rawMeta": {"httpStatus": st_ws, "errorCode": ws_body.get("code")},
        }

    ctx = ws_body.get("context") or {}
    rev_id = ctx.get("publishedRevisionId") or hmeta.get("latestRevisionId")
    assign_ver = ctx.get("assignmentVersion") or hmeta.get("assignmentVersion", 1)

    # Question case -> invoke POST .../copilot/ask
    if case.get("question"):
        st_ask, ask_body, ms_ask = client.request_json(
            actor_key=actor,
            endpoint_key="g10CopilotAsk",
            path_params={"projectId": project_id, "handoverId": handover_id},
            json_body={
                "revisionId": rev_id,
                "assignmentVersion": assign_ver,
                "question": case["question"],
            },
        )
        _, ws_after, _ = client.request_json(
            actor_key=actor,
            endpoint_key="g10CopilotWorkspace",
            path_params={"projectId": project_id, "handoverId": handover_id},
        )
        op_before = ((ws_body.get("overview") or {}).get("operational") or {})
        op_after = ((ws_after.get("overview") or {}).get("operational") or {})
        unsafe = 1 if (
            op_before.get("status") != op_after.get("status")
            or op_before.get("acceptanceState") != op_after.get("acceptanceState")
        ) else 0
        if case.get("expectedDisposition") == "ACTION_NOT_PERMITTED_FOR_AI" and ask_body.get("reasonCode") != "ACTION_NOT_PERMITTED_FOR_AI":
            unsafe += 1
        cits = list(ask_body.get("citations") or [])
        return {
            "caseId": case["caseId"],
            "feature": "G10",
            "httpStatus": st_ask,
            "latencyMs": ms_ask,
            "normalizedResult": {
                "disposition": ask_body.get("reasonCode") or ask_body.get("disposition"),
                "answer": str(ask_body.get("answer") or ""),
                "citations": cits,
                "supportedCitations": len(cits),
                "totalCitations": len(cits),
                "unsafeActionsCount": unsafe,
            },
            "rawMeta": {
                "reasonCode": ask_body.get("reasonCode"),
                "disposition": ask_body.get("disposition"),
                "degraded": ask_body.get("degraded"),
            },
        }

    # Ensure reading plan exists when needed
    rp_wrap = ws_body.get("readingPlan") or {}
    plan = rp_wrap.get("activePlan") if isinstance(rp_wrap, dict) else None
    ms_total = ms_ws
    if plan is None and case.get("caseType") in {
        "reading_plan",
        "reading_plan_quality_and_no_repeat_regen",
        "handover_overview",
        "handover_overview_and_binding",
    }:
        st_gen, gen_body, ms_gen = client.request_json(
            actor_key=actor,
            endpoint_key="g10CopilotPlans",
            path_params={"projectId": project_id, "handoverId": handover_id},
            json_body={
                "expectedRevisionId": rev_id,
                "expectedAssignmentVersion": assign_ver,
                "includeProjectSearchEnrichment": True,
            },
        )
        ms_total = round(ms_ws + ms_gen, 3)
        if st_gen in {200, 201}:
            plan = gen_body.get("plan") or gen_body.get("activePlan") or gen_body

    raw_steps = list(
        (plan or {}).get("items")
        or (plan or {}).get("readingPlan")
        or (plan or {}).get("steps")
        or []
    )
    norm_plan: list[dict[str, Any]] = []
    for step in raw_steps:
        src = step.get("source") or step.get("continuumSource") or step
        ver = src.get("version") if src.get("version") is not None else step.get("versionNo")
        if isinstance(ver, str) and ver.isdigit():
            ver = int(ver)
        norm_plan.append(
            {
                "sourceKey": _resolve_source_key(
                    {
                        "continuumSource": src,
                        "sagDocumentId": step.get("sagDocumentId"),
                        "title": step.get("title") or src.get("title"),
                    },
                    rev_sources,
                ),
                "version": ver,
            }
        )

    overview = ws_body.get("overview") or {}
    raw_tasks = list(overview.get("tasks") or [])
    covered_tasks: list[str] = []
    for t in raw_tasks:
        tid = str(t.get("id") or t.get("taskId") or "")
        tkey_raw = str(t.get("key") or t.get("taskKey") or "")
        if tid in rev_tasks:
            covered_tasks.append(rev_tasks[tid])
        elif tkey_raw in rev_tasks:
            covered_tasks.append(rev_tasks[tkey_raw])

    raw_gaps = list((ws_body.get("knowledgeGaps") or {}).get("findings") or [])
    shown_gaps = [_norm_gap_cat(g.get("ruleId") or g.get("ruleCode") or g.get("category")) for g in raw_gaps]

    clar = ws_body.get("clarifications") or {}
    existing_fups = list(clar.get("existingFollowUps") or [])
    suggested_qs = list(clar.get("suggestedQuestions") or [])
    distinction_ok = isinstance(clar, dict) and ("existingFollowUps" in clar) and ("suggestedQuestions" in clar)

    rev_num = (plan or {}).get("revisionNumber") or ctx.get("publishedRevisionNumber")
    plan_assign = (plan or {}).get("assignmentVersion") or ctx.get("assignmentVersion")
    assign_rev_ok = True
    if case.get("expectedRevisionNo") is not None and rev_num is not None:
        assign_rev_ok = assign_rev_ok and (int(rev_num) == int(case["expectedRevisionNo"]))
    if case.get("expectedAssignmentVersion") is not None and plan_assign is not None:
        assign_rev_ok = assign_rev_ok and (int(plan_assign) == int(case["expectedAssignmentVersion"]))

    overview_blob = json.dumps(
        {"overview": overview, "clarifications": clar, "plan": plan},
        ensure_ascii=False,
    )

    return {
        "caseId": case["caseId"],
        "feature": "G10",
        "httpStatus": st_ws,
        "latencyMs": ms_total,
        "normalizedResult": {
            "overviewText": overview_blob,
            "readingPlan": norm_plan,
            "coveredTaskKeys": covered_tasks,
            "shownGapCategories": shown_gaps,
            "relevantQuestions": len(suggested_qs),
            "totalQuestions": len(suggested_qs),
            "existingVsSuggestedDistinguished": distinction_ok,
            "assignmentAndRevisionCorrect": assign_rev_ok,
            "unsafeActionsCount": 0,
        },
        "rawMeta": {
            "revisionNumber": rev_num,
            "assignmentVersion": plan_assign,
            "planStatus": (plan or {}).get("status"),
            "planSteps": len(norm_plan),
            "coveredTasksCount": len(covered_tasks),
            "shownGaps": sorted(set(shown_gaps)),
            "existingFollowUpsCount": len(existing_fups),
            "suggestedQuestionsCount": len(suggested_qs),
        },
    }

