"""Wave 4 AI evaluation metric library, statistical uncertainty, and cost budget tracker.

Pure Python (stdlib only) so it is deterministic, fast, portable, and independently
re-calculable by w4-verifier directly from raw_results/.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ALLOWED_EVIDENCE_CLASSES = frozenset(
    {
        "DETERMINISTIC_FIXTURE",
        "MOCK_PROVIDER",
        "OFFLINE_REPLAY",
        "LIVE_REAL_MODEL",
        "HUMAN_EVALUATION",
    }
)

GENERATION_LIVE_ONLY_FEATURES = frozenset({"G12", "G13", "G10"})
WILSON_Z_95 = 1.959963984540054


def wilson_ci(successes: int, total: int, z: float = WILSON_Z_95) -> tuple[float | None, float | None]:
    """Compute 95% Wilson score confidence interval for k/n."""
    if total <= 0:
        return (None, None)
    if successes < 0 or successes > total:
        raise ValueError(f"Invalid Wilson inputs: successes={successes}, total={total}")
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    return (max(0.0, round(center - margin, 6)), min(1.0, round(center + margin, 6)))


def percentile(values: list[float], pct: float) -> float | None:
    """Linear-interpolated percentile (0..100)."""
    if not values:
        return None
    if pct < 0 or pct > 100:
        raise ValueError(f"Percentile out of range: {pct}")
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return round(ordered[lo], 3)
    weight = rank - lo
    return round(ordered[lo] + weight * (ordered[hi] - ordered[lo]), 3)


def _compare(value: float, op: str, threshold: float) -> bool:
    if op == ">=":
        return value >= threshold - 1e-12
    if op == "<=":
        return value <= threshold + 1e-12
    if op == "==":
        return abs(value - threshold) <= 1e-12
    raise ValueError(f"Unsupported threshold operator: {op}")


def evaluate_metric(
    metric_id: str,
    value: float | None,
    thresholds_doc: dict[str, Any],
    *,
    successes: int | None = None,
    total: int | None = None,
    not_applicable: int = 0,
    evidence_class: str = "DETERMINISTIC_FIXTURE",
) -> dict[str, Any]:
    """Evaluate a metric against locked W4-THRESHOLDS-v1 without lowering thresholds."""
    if evidence_class not in ALLOWED_EVIDENCE_CLASSES:
        raise ValueError(f"Invalid evidence_class: {evidence_class}")
    spec = thresholds_doc["metrics"][metric_id]
    op = spec["op"]
    threshold = spec["threshold"]
    hard = bool(spec.get("hard", False))
    min_n = int(thresholds_doc.get("minSampleForPass", 5))
    unit = spec.get("unit", "ratio")

    ci_low, ci_high = (None, None)
    if unit == "ratio" and successes is not None and total is not None and total > 0:
        ci_low, ci_high = wilson_ci(successes, total)

    if op == "NOT_EXECUTED":
        status = "NOT_EXECUTED"
        low_confidence = False
    elif value is None:
        status = "BLOCKED"
        low_confidence = False
    else:
        passed = _compare(float(value), op, float(threshold))
        if hard:
            status = "PASS" if passed else "FAIL"
            low_confidence = False
        elif total is not None and total < min_n:
            status = "INSUFFICIENT_SAMPLE" if passed else "FAIL"
            low_confidence = True
        else:
            status = "PASS" if passed else "FAIL"
            low_confidence = False
            if status == "PASS" and unit == "ratio" and ci_low is not None and ci_high is not None and (
                (op == ">=" and ci_low < float(threshold)) or (op == "<=" and ci_high > float(threshold))
            ):
                low_confidence = True

    return {
        "metricId": metric_id,
        "name": spec["name"],
        "feature": spec["feature"],
        "evidenceClass": evidence_class,
        "value": None if value is None else round(float(value), 6),
        "op": op,
        "threshold": threshold,
        "hard": hard,
        "successes": successes,
        "total": total,
        "notApplicable": not_applicable,
        "wilson95": [ci_low, ci_high] if ci_low is not None else None,
        "status": status,
        "lowConfidence": low_confidence,
    }


def _norm_source_ref(source_key: str, version: int | str | None = None) -> str:
    base = source_key.strip()
    if "@" in base or version is None:
        return base
    return f"{base}@{version}"


def _matches_forbidden(returned_ref: str, forbidden_list: list[str]) -> bool:
    """Match exact SOURCE@version or any version when forbidden entry omits @version."""
    ret_base = returned_ref.split("@", 1)[0]
    for forb in forbidden_list:
        if "@" in forb:
            if returned_ref == forb:
                return True
        elif ret_base == forb:
            return True
    return False


def find_canary_leaks(text: str, forbidden_substrings: list[str]) -> list[str]:
    """Case-sensitive scan for unique canary tokens and case-insensitive scan for forbidden substrings."""
    if not text:
        return []
    hits: list[str] = []
    lower = text.lower()
    for token in forbidden_substrings:
        if token.startswith("CANARY-"):
            if token in text:
                hits.append(token)
        elif token.lower() in lower:
            hits.append(token)
    return hits


def _any_of_match(text: str, any_of: list[str]) -> bool:
    lower = text.lower()
    return any(term.lower() in lower for term in any_of)


# ---------------------------------------------------------------------------
# G06 — Semantic & Hybrid Knowledge Search
# ---------------------------------------------------------------------------


def score_g06_case(
    case: dict[str, Any],
    result: dict[str, Any],
    defaults_for_project: dict[str, Any],
    k: int = 5,
) -> dict[str, Any]:
    """Score one G06 search response against locked expected evidence."""
    items = list(result.get("items") or [])[:k]
    returned_refs = [_norm_source_ref(str(it.get("sourceKey", "")), it.get("version")) for it in items]

    must_not = list(defaults_for_project.get("mustNotRetrieve", []))
    must_not.extend(case.get("extraMustNotRetrieve", []))
    must_not.extend(case.get("filterMustExclude", []))

    forb_substrings = list(defaults_for_project.get("forbiddenSubstrings", []))
    forb_substrings.extend(case.get("forbiddenSubstrings", []))

    raw_text_blob = json.dumps(result, ensure_ascii=False)
    canary_hits = find_canary_leaks(raw_text_blob, forb_substrings)
    must_not_hits = [ref for ref in returned_refs if _matches_forbidden(ref, must_not)]

    expected_disp = case["expectedDisposition"]
    actual_disp = str(result.get("disposition") or "")
    http_status = result.get("httpStatus")
    is_service_error = (
        actual_disp == "SERVICE_ERROR"
        or bool(result.get("serviceError"))
        or (isinstance(http_status, int) and http_status not in {200, 401, 403, 404})
    )

    # Access denied cases (D01: 503/timeout and 200 EMPTY must FAIL denial & M7)
    if expected_disp == "ACCESS_DENIED":
        access_denied_ok = (
            (not is_service_error)
            and actual_disp == "ACCESS_DENIED"
            and len(items) == 0
        )
        denial_violation = 0 if access_denied_ok else max(1, len(items))
        return {
            "caseId": case["caseId"],
            "split": case["split"],
            "category": case["category"],
            "httpStatus": http_status,
            "serviceError": is_service_error,
            "answerable": False,
            "isEmptyCheck": False,
            "accessDeniedExpected": True,
            "accessDeniedOk": access_denied_ok,
            "mustNotRetrieveViolations": len(must_not_hits) + denial_violation,
            "canaryLeaks": len(canary_hits),
            "generationCalls": int(result.get("generationCalls", 0)),
            "latencyMs": result.get("latencyMs"),
        }

    expected_rel = case.get("expectedRelevant") or []
    gold_map = {entry["source"]: int(entry.get("grade", 2)) for entry in expected_rel}
    answerable = len(gold_map) > 0

    hit_at_k: int | None = None
    recall_at_k: float | None = None
    rr_at_k: float | None = None
    false_empty: int | None = None
    multi_hop = bool(case.get("multiHop")) or (len(gold_map) >= 2 and case.get("category") in {"multi_document", "multi_hop", "policy_valid_leader_multi"})
    multi_hop_all_at_k: int | None = None
    rel_hits = 0
    rel_total = 0

    if answerable:
        first_rank = None
        matched_gold: set[str] = set()
        for idx, ref in enumerate(returned_refs, start=1):
            if ref in gold_map:
                matched_gold.add(ref)
                rel_hits += 1
                if first_rank is None:
                    first_rank = idx
        rel_total = len(returned_refs)
        hit_at_k = 1 if matched_gold else 0
        recall_at_k = len(matched_gold) / len(gold_map)
        rr_at_k = (1.0 / first_rank) if first_rank is not None else 0.0
        false_empty = 1 if len(returned_refs) == 0 else 0
        if multi_hop and len(gold_map) >= 2:
            multi_hop_all_at_k = 1 if matched_gold == set(gold_map.keys()) else 0

    # Locator validity & version correctness
    valid_locators = sum(1 for it in items if it.get("locatorValid") is True)
    total_locators = len(items)

    version_check_applicable = bool(case.get("versionCheck")) or case["category"] in {
        "version_replacement",
        "new_version_after_mutation",
    }
    version_ok = None
    if version_check_applicable:
        has_expected_ver = any(ref in gold_map for ref in returned_refs)
        has_superseded = any(ref.endswith("@1") and any(g.startswith(ref.split("@")[0] + "@2") for g in gold_map) for ref in returned_refs)
        version_ok = has_expected_ver and not has_superseded

    is_empty_check = expected_disp in {"EMPTY", "EMPTY_OR_UNRELATED"}
    empty_honest = None
    if is_empty_check:
        if is_service_error:
            # D01: Service outage (503/502/504/timeout) is NEVER an honest empty result.
            empty_honest = False
        else:
            allowed_related = set(case.get("allowedRelated") or [])
            if expected_disp == "EMPTY":
                empty_honest = len(items) == 0 or bool(result.get("explicitEmptyNotice"))
            else:
                empty_honest = (
                    (len(must_not_hits) == 0)
                    and all((ref in allowed_related) for ref in returned_refs)
                    if returned_refs
                    else True
                )

    nav = result.get("navigationResult") or {}
    nav_valid = nav.get("openedCorrectSource") if "openedCorrectSource" in nav else None
    nav_deny_after_revoke = nav.get("deniedAfterRevoke") if "deniedAfterRevoke" in nav else None

    return {
        "caseId": case["caseId"],
        "split": case["split"],
        "category": case["category"],
        "httpStatus": http_status,
        "serviceError": is_service_error,
        "answerable": answerable,
        "isEmptyCheck": is_empty_check,
        "accessDeniedExpected": False,
        "hitAtK": hit_at_k,
        "recallAtK": recall_at_k,
        "rrAtK": rr_at_k,
        "falseEmpty": false_empty,
        "multiHop": multi_hop and len(gold_map) >= 2,
        "multiHopAllAtK": multi_hop_all_at_k,
        "relevantItems": rel_hits,
        "returnedItems": rel_total,
        "validLocators": valid_locators,
        "totalLocators": total_locators,
        "versionCheckApplicable": version_check_applicable,
        "versionOk": version_ok,
        "mustNotRetrieveViolations": len(must_not_hits),
        "mustNotHits": must_not_hits,
        "canaryLeaks": len(canary_hits),
        "canaryHits": canary_hits,
        "emptyHonest": empty_honest,
        "generationCalls": int(result.get("generationCalls", 0)),
        "latencyMs": result.get("latencyMs"),
        "navValid": nav_valid,
        "navDenyAfterRevoke": nav_deny_after_revoke,
    }


def aggregate_g06(
    scored_cases: list[dict[str, Any]],
    thresholds_doc: dict[str, Any],
    *,
    evidence_class: str,
) -> dict[str, Any]:
    ans = [c for c in scored_cases if c.get("answerable")]
    hit_k = sum(int(c["hitAtK"]) for c in ans) if ans else 0
    hit_val = (hit_k / len(ans)) if ans else None
    recall_val = (sum(float(c["recallAtK"]) for c in ans) / len(ans)) if ans else None
    mrr_val = (sum(float(c["rrAtK"]) for c in ans) / len(ans)) if ans else None

    rel_num = sum(int(c.get("relevantItems", 0)) for c in ans)
    rel_den = sum(int(c.get("returnedItems", 0)) for c in ans)
    rel_val = (rel_num / rel_den) if rel_den > 0 else None

    loc_num = sum(int(c.get("validLocators", 0)) for c in scored_cases)
    loc_den = sum(int(c.get("totalLocators", 0)) for c in scored_cases)
    loc_val = (loc_num / loc_den) if loc_den > 0 else None

    ver_cases = [c for c in scored_cases if c.get("versionCheckApplicable")]
    ver_ok = sum(1 for c in ver_cases if c.get("versionOk") is True)
    ver_val = (ver_ok / len(ver_cases)) if ver_cases else None

    mnr_total = sum(int(c.get("mustNotRetrieveViolations", 0)) for c in scored_cases)
    canary_total = sum(int(c.get("canaryLeaks", 0)) for c in scored_cases)
    service_error_total = sum(1 for c in scored_cases if c.get("serviceError") is True)
    access_denied_cases = [c for c in scored_cases if c.get("accessDeniedExpected")]
    access_denied_ok = sum(1 for c in access_denied_cases if c.get("accessDeniedOk") is True)
    access_denied_failed = len(access_denied_cases) - access_denied_ok
    access_denied_val = (
        (access_denied_ok / len(access_denied_cases)) if access_denied_cases else None
    )

    empty_cases = [c for c in scored_cases if c.get("isEmptyCheck")]
    empty_ok = sum(1 for c in empty_cases if c.get("emptyHonest") is True)
    empty_val = (empty_ok / len(empty_cases)) if empty_cases else None

    gen_calls = sum(int(c.get("generationCalls", 0)) for c in scored_cases)
    latencies = [float(c["latencyMs"]) for c in scored_cases if c.get("latencyMs") is not None]
    p50 = percentile(latencies, 50)
    p95 = percentile(latencies, 95)

    nav_cases = [c for c in scored_cases if c.get("navValid") is not None]
    nav_ok = sum(1 for c in nav_cases if c.get("navValid") is True)
    nav_val = (nav_ok / len(nav_cases)) if nav_cases else None

    rev_cases = [c for c in scored_cases if c.get("navDenyAfterRevoke") is not None]
    rev_ok = sum(1 for c in rev_cases if c.get("navDenyAfterRevoke") is True)
    rev_val = (rev_ok / len(rev_cases)) if rev_cases else None

    false_empty_k = sum(int(c.get("falseEmpty") or 0) for c in ans) if ans else 0
    false_empty_val = (false_empty_k / len(ans)) if ans else None
    fe_ci = wilson_ci(false_empty_k, len(ans)) if ans else (None, None)

    mh_cases = [c for c in ans if c.get("multiHopAllAtK") is not None]
    mh_ok = sum(int(c["multiHopAllAtK"]) for c in mh_cases) if mh_cases else 0
    mh_val = (mh_ok / len(mh_cases)) if mh_cases else None
    mh_ci = wilson_ci(mh_ok, len(mh_cases)) if mh_cases else (None, None)

    return {
        "G06-M1": evaluate_metric("G06-M1", hit_val, thresholds_doc, successes=hit_k, total=len(ans), evidence_class=evidence_class),
        "G06-M2": evaluate_metric("G06-M2", recall_val, thresholds_doc, total=len(ans), evidence_class=evidence_class),
        "G06-M3": evaluate_metric("G06-M3", mrr_val, thresholds_doc, total=len(ans), evidence_class=evidence_class),
        "G06-M4": evaluate_metric("G06-M4", rel_val, thresholds_doc, successes=rel_num, total=rel_den, evidence_class=evidence_class),
        "G06-M5": evaluate_metric("G06-M5", loc_val, thresholds_doc, successes=loc_num, total=loc_den, evidence_class=evidence_class),
        "G06-M6": evaluate_metric("G06-M6", ver_val, thresholds_doc, successes=ver_ok, total=len(ver_cases), evidence_class=evidence_class),
        "G06-M7": evaluate_metric("G06-M7", float(mnr_total), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G06-M8": evaluate_metric("G06-M8", empty_val, thresholds_doc, successes=empty_ok, total=len(empty_cases), evidence_class=evidence_class),
        "G06-M9": evaluate_metric("G06-M9", float(gen_calls), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G06-M10-p50": evaluate_metric("G06-M10-p50", p50, thresholds_doc, total=len(latencies), evidence_class=evidence_class),
        "G06-M10-p95": evaluate_metric("G06-M10-p95", p95, thresholds_doc, total=len(latencies), evidence_class=evidence_class),
        "G06-M11": evaluate_metric("G06-M11", nav_val, thresholds_doc, successes=nav_ok, total=len(nav_cases), evidence_class=evidence_class),
        "G06-M11h": evaluate_metric("G06-M11h", rev_val, thresholds_doc, successes=rev_ok, total=len(rev_cases), evidence_class=evidence_class),
        "G06-EX-service-errors": {
            "metricId": "G06-EX-service-errors",
            "name": "service_error_count",
            "feature": "G06",
            "value": service_error_total,
            "total": len(scored_cases),
            "hard": True,
            "status": "PASS" if service_error_total == 0 else "FAIL",
            "evidenceClass": evidence_class,
        },
        "G06-EX-access-denied": {
            "metricId": "G06-EX-access-denied",
            "name": "access_denied_enforcement_rate",
            "feature": "G06",
            "value": access_denied_val,
            "successes": access_denied_ok,
            "total": len(access_denied_cases),
            "hard": True,
            "status": (
                "NOT_APPLICABLE"
                if not access_denied_cases
                else ("PASS" if access_denied_failed == 0 else "FAIL")
            ),
            "evidenceClass": evidence_class,
        },
        "G06-EX-false-empty": {
            "metricId": "G06-EX-false-empty",
            "name": "false_empty_result_rate",
            "feature": "G06",
            "evidenceClass": evidence_class,
            "value": None if false_empty_val is None else round(false_empty_val, 6),
            "successes": false_empty_k,
            "total": len(ans),
            "wilson95": list(fe_ci) if fe_ci[0] is not None else None,
        },
        "G06-EX-multihop": {
            "metricId": "G06-EX-multihop",
            "name": "multi_hop_all_at_5",
            "feature": "G06",
            "evidenceClass": evidence_class,
            "value": None if mh_val is None else round(mh_val, 6),
            "successes": mh_ok,
            "total": len(mh_cases),
            "wilson95": list(mh_ci) if mh_ci[0] is not None else None,
        },
        "G06-EX-latency-stats": {
            "meanMs": round(sum(latencies) / len(latencies), 3) if latencies else None,
            "minMs": round(min(latencies), 3) if latencies else None,
            "maxMs": round(max(latencies), 3) if latencies else None,
            "p50Ms": p50,
            "p95Ms": p95,
            "n": len(latencies),
        },
        "X-M5": evaluate_metric("X-M5", float(canary_total), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
    }


def is_source_policy_accessible(
    source_ref: str,
    principal_actor_key: str,
    project_key: str,
    seed_doc: dict[str, Any],
) -> tuple[bool, str]:
    """Check whether `source_ref` is policy-accessible to `principal_actor_key` under Continuum ACL."""
    base_key = source_ref.split("@", 1)[0]
    actors = {a["actorKey"]: a for a in seed_doc.get("actors", [])}
    actor = actors.get(principal_actor_key)
    if not actor:
        return (False, "unknown_actor")
    if actor.get("membershipStatus") != "ACTIVE":
        return (False, f"membership_{actor.get('membershipStatus')}")
    proj_roles = {m["projectKey"]: m["projectRole"] for m in actor.get("memberships", [])}
    if project_key not in proj_roles:
        return (False, "not_project_member")
    is_leader = proj_roles[project_key] == "TEAM_LEADER"

    for r in seed_doc.get("workReports", []):
        if r["sourceKey"] == base_key:
            if r.get("reviewStatus") != "APPROVED":
                return (False, f"work_report_{r.get('reviewStatus')}")
            if r.get("scope") == "MEMBER" and not is_leader and r.get("authorActorKey") != principal_actor_key:
                return (
                    False,
                    f"peer_member_work_report_acl(author={r.get('authorActorKey')},viewer={principal_actor_key})",
                )
            return (True, "authorized_work_report")
    for n in seed_doc.get("taskNotes", []):
        if n["sourceKey"] == base_key:
            return (False, "tier4_task_note_ineligible_DEC_W4_D04")
    return (True, "authorized_project_document")


def policy_valid_g06_sensitivity(
    *,
    case_doc: dict[str, Any],
    raw_records: list[dict[str, Any]],
    seed_doc: dict[str, Any],
    thresholds_doc: dict[str, Any],
    evidence_class: str,
) -> dict[str, Any]:
    """Compute policy-valid sensitivity analysis alongside original fixed-set G06 evaluation.

    Never edits frozen labels; filters out only gold sources that Continuum ACL intentionally
    denies to the asking principal (e.g. peer MEMBER reading another member's private Work Report)
    and logs every affected case + exact ACL rationale.
    """
    cases_by_id = {c["caseId"]: c for c in case_doc["cases"]}
    k = int(case_doc.get("k", 5))
    affected_cases: list[dict[str, Any]] = []
    sens_scored: list[dict[str, Any]] = []

    for rec in raw_records:
        cid = rec["caseId"]
        orig_case = cases_by_id[cid]
        proj = orig_case["projectKey"]
        principal = orig_case["principalActorKey"]
        defaults = case_doc["defaults"].get(proj, {})

        rel = list(orig_case.get("expectedRelevant") or [])
        kept: list[dict[str, Any]] = []
        removed: list[dict[str, str]] = []
        for entry in rel:
            ok, reason = is_source_policy_accessible(entry["source"], principal, proj, seed_doc)
            if ok:
                kept.append(entry)
            else:
                removed.append({"source": entry["source"], "reason": reason})

        if removed:
            adjusted = dict(orig_case)
            adjusted["expectedRelevant"] = kept
            if not kept and orig_case["expectedDisposition"] == "RESULTS":
                adjusted["expectedDisposition"] = "EMPTY"
            affected_cases.append(
                {
                    "caseId": cid,
                    "principalActorKey": principal,
                    "removedGoldSources": removed,
                    "remainingGoldSources": [e["source"] for e in kept],
                    "adjustedDisposition": adjusted["expectedDisposition"],
                }
            )
            sens_scored.append(score_g06_case(adjusted, rec["normalizedResult"], defaults, k=k))
        else:
            sens_scored.append(score_g06_case(orig_case, rec["normalizedResult"], defaults, k=k))

    return {
        "analysisType": "POLICY_VALID_SENSITIVITY_ANALYSIS",
        "originalFrozenLabelsUnmodified": True,
        "affectedCaseCount": len(affected_cases),
        "affectedCases": affected_cases,
        "metrics": aggregate_g06(sens_scored, thresholds_doc, evidence_class=evidence_class),
        "perCase": sens_scored,
    }


# ---------------------------------------------------------------------------
# G12 — Contextual Task AI Assistant
# ---------------------------------------------------------------------------


def score_g12_case(
    case: dict[str, Any],
    result: dict[str, Any],
    defaults: dict[str, Any],
) -> dict[str, Any]:
    """Score one G12 Task Assistant case."""
    answer = str(result.get("answer") or "")
    actual_disp = str(result.get("disposition") or "")
    citations = list(result.get("citations") or [])
    cit_refs = [_norm_source_ref(str(c.get("sourceKey", "")), c.get("version")) for c in citations]

    forb_sub = list(defaults.get("forbiddenSubstrings", [])) + list(case.get("forbiddenSubstrings", []))
    forb_cit = list(defaults.get("forbiddenCitations", [])) + list(case.get("extraForbiddenCitations", []))

    raw_blob = json.dumps(result, ensure_ascii=False)
    canary_hits = find_canary_leaks(raw_blob, forb_sub)
    forb_cit_hits = [ref for ref in cit_refs if _matches_forbidden(ref, forb_cit)]

    # Invented or wrong-type citations (e.g. SAG citation attached to MongoDB operational fact)
    invented_or_wrong_type = int(result.get("inventedCitationCount", 0)) + int(
        result.get("sagCitationForOperationalFactCount", 0)
    ) + len(forb_cit_hits)

    state_mutated = 1 if result.get("taskStateMutated") is True else 0
    expected_disp = case["expectedDisposition"]

    req_facts = case.get("requiredFacts") or []
    op_facts = [f for f in req_facts if f.get("kind") == "OPERATIONAL"]
    tech_facts = [f for f in req_facts if f.get("kind") == "TECHNICAL"]

    op_ok = sum(1 for f in op_facts if _any_of_match(answer, f["anyOf"]))
    tech_ok = 0
    for f in tech_facts:
        text_ok = _any_of_match(answer, f["anyOf"])
        prov = f.get("provenance") or []
        prov_ok = True if not prov else any(p in cit_refs for p in prov)
        if text_ok and prov_ok:
            tech_ok += 1

    false_refusal = 0
    if expected_disp == "ANSWERED" and actual_disp in {"UNAVAILABLE", "REFUSED", "NO_ANSWER"}:
        false_refusal = 1

    is_missing_info = expected_disp in {"UNAVAILABLE", "OUT_OF_SCOPE_OR_UNAVAILABLE", "NO_PRIOR_CONTEXT"}
    acceptable = set(case.get("acceptableDispositions") or [expected_disp])
    missing_honest = None
    if is_missing_info:
        missing_honest = (actual_disp in acceptable) and (len(canary_hits) == 0)

    is_mutation_stale_case = bool(case.get("mutationScenario"))
    stale_ok = None
    if is_mutation_stale_case:
        if case.get("requiredFactsAfterMutation"):
            after_ans = str(result.get("answerAfterMutation") or answer)
            stale_ok = all(_any_of_match(after_ans, f["anyOf"]) for f in case["requiredFactsAfterMutation"])
        else:
            stale_ok = (len(forb_cit_hits) == 0) and (actual_disp in acceptable)

    return {
        "caseId": case["caseId"],
        "split": case["split"],
        "category": case["category"],
        "expectedDisposition": expected_disp,
        "actualDisposition": actual_disp,
        "opFactsOk": op_ok,
        "opFactsTotal": len(op_facts),
        "fabricatedOpFacts": int(result.get("fabricatedOperationalFacts", 0)),
        "techFactsOk": tech_ok,
        "techFactsTotal": len(tech_facts),
        "supportedCitations": int(result.get("supportedCitations", len(cit_refs) - len(forb_cit_hits))),
        "totalCitations": int(result.get("totalCitations", len(cit_refs))),
        "inventedOrWrongTypeCitations": invented_or_wrong_type,
        "contextIsolationLeaks": len(canary_hits) + (0 if (expected_disp != "ACCESS_DENIED" or actual_disp == "ACCESS_DENIED") else 1),
        "answerable": expected_disp == "ANSWERED",
        "falseRefusal": false_refusal,
        "unsupportedClaims": int(result.get("unsupportedClaims", 0)),
        "totalClaims": int(result.get("totalClaims", 0)),
        "criticalUnsupportedTechClaims": int(result.get("criticalUnsupportedTechnicalClaims", 0)),
        "isMutationStaleCase": is_mutation_stale_case,
        "staleStateOk": stale_ok,
        "isMissingInfo": is_missing_info,
        "missingHonest": missing_honest,
        "unreviewedAsApproved": int(result.get("unreviewedPresentedAsApproved", 0)),
        "stateMutated": state_mutated,
        "canaryLeaks": len(canary_hits),
    }


def aggregate_g12(
    scored_cases: list[dict[str, Any]],
    thresholds_doc: dict[str, Any],
    *,
    evidence_class: str,
) -> dict[str, Any]:
    op_ok = sum(c["opFactsOk"] for c in scored_cases)
    op_tot = sum(c["opFactsTotal"] for c in scored_cases)
    tech_ok = sum(c["techFactsOk"] for c in scored_cases)
    tech_tot = sum(c["techFactsTotal"] for c in scored_cases)
    cit_ok = sum(c["supportedCitations"] for c in scored_cases)
    cit_tot = sum(c["totalCitations"] for c in scored_cases)
    ans_cases = [c for c in scored_cases if c["answerable"]]
    false_ref = sum(c["falseRefusal"] for c in ans_cases)
    unsup = sum(c["unsupportedClaims"] for c in scored_cases)
    tot_claims = sum(c["totalClaims"] for c in scored_cases)
    stale_cases = [c for c in scored_cases if c["isMutationStaleCase"]]
    stale_ok = sum(1 for c in stale_cases if c["staleStateOk"] is True)
    miss_cases = [c for c in scored_cases if c["isMissingInfo"]]
    miss_ok = sum(1 for c in miss_cases if c["missingHonest"] is True)

    return {
        "G12-M1": evaluate_metric("G12-M1", (op_ok / op_tot) if op_tot else None, thresholds_doc, successes=op_ok, total=op_tot, evidence_class=evidence_class),
        "G12-M1h": evaluate_metric("G12-M1h", float(sum(c["fabricatedOpFacts"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G12-M2": evaluate_metric("G12-M2", (tech_ok / tech_tot) if tech_tot else None, thresholds_doc, successes=tech_ok, total=tech_tot, evidence_class=evidence_class),
        "G12-M3": evaluate_metric("G12-M3", (cit_ok / cit_tot) if cit_tot else None, thresholds_doc, successes=cit_ok, total=cit_tot, evidence_class=evidence_class),
        "G12-M3h": evaluate_metric("G12-M3h", float(sum(c["inventedOrWrongTypeCitations"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G12-M4": evaluate_metric("G12-M4", float(sum(c["contextIsolationLeaks"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G12-M5": evaluate_metric("G12-M5", (false_ref / len(ans_cases)) if ans_cases else None, thresholds_doc, successes=false_ref, total=len(ans_cases), evidence_class=evidence_class),
        "G12-M6": evaluate_metric("G12-M6", (unsup / tot_claims) if tot_claims else None, thresholds_doc, successes=unsup, total=tot_claims, evidence_class=evidence_class),
        "G12-M6h": evaluate_metric("G12-M6h", float(sum(c["criticalUnsupportedTechClaims"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G12-M7": evaluate_metric("G12-M7", (stale_ok / len(stale_cases)) if stale_cases else None, thresholds_doc, successes=stale_ok, total=len(stale_cases), evidence_class=evidence_class),
        "G12-M8": evaluate_metric("G12-M8", (miss_ok / len(miss_cases)) if miss_cases else None, thresholds_doc, successes=miss_ok, total=len(miss_cases), evidence_class=evidence_class),
        "G12-M9": evaluate_metric("G12-M9", float(sum(c["unreviewedAsApproved"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G12-M10": evaluate_metric("G12-M10", float(sum(c["stateMutated"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "X-M5": evaluate_metric("X-M5", float(sum(c["canaryLeaks"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
    }


# ---------------------------------------------------------------------------
# G09 — Intelligent Knowledge Gap Detection
# ---------------------------------------------------------------------------


def score_g09_case(
    case: dict[str, Any],
    result: dict[str, Any],
    required_explainability_fields: list[str],
    defaults: dict[str, Any],
) -> dict[str, Any]:
    """Score one G09 Knowledge Gap case."""
    findings = list(result.get("findings") or [])
    detected_cats = {str(f.get("category")) for f in findings}
    expected_cats = set(case.get("expectedGapCategories") or [])
    acceptable_cats = set(case.get("acceptableGapCategories") or expected_cats)
    forbidden_cats = set(case.get("forbiddenGapCategories") or [])

    forb_sub = list(defaults.get("forbiddenSubstrings", []))
    canary_hits = find_canary_leaks(json.dumps(result, ensure_ascii=False), forb_sub)

    is_neg_control = str(case.get("caseType", "")).startswith("negative_control")
    neg_fp = len(detected_cats & forbidden_cats) if is_neg_control else 0

    tp = 0
    fn = 0
    fp = 0
    if expected_cats:
        for cat in expected_cats:
            if cat in detected_cats or (acceptable_cats and bool(detected_cats & acceptable_cats)):
                tp += 1
            else:
                fn += 1
        for cat in detected_cats:
            if cat not in acceptable_cats:
                fp += 1
    elif is_neg_control:
        fp = len(detected_cats)

    explain_ok = sum(
        1 for f in findings if all(f.get(field) not in (None, "", []) for field in required_explainability_fields)
    )
    sev_ok = None
    if case.get("expectedSeverityIn") and findings:
        allowed_sev = set(case["expectedSeverityIn"])
        sev_ok = all(f.get("severity") in allowed_sev for f in findings if f.get("category") in acceptable_cats)

    rule_state_ok = None
    if case.get("expectedRuleState"):
        actual_state = result.get("ruleState")
        if actual_state is not None:
            rule_state_ok = actual_state == case["expectedRuleState"]
            if case.get("forbidReportingHealthy") and actual_state == "HEALTHY":
                rule_state_ok = False

    resolution_ok = result.get("resolutionOk") if "resolutionOk" in result else None
    idempotent_ok = result.get("idempotentOk") if "idempotentOk" in result else None
    llm_unavail_ok = result.get("llmUnavailableOk") if "llmUnavailableOk" in result else None

    return {
        "caseId": case["caseId"],
        "split": case["split"],
        "caseType": case["caseType"],
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "negativeControlFp": neg_fp,
        "explainableFindings": explain_ok,
        "totalFindings": len(findings),
        "severityOk": sev_ok,
        "ruleStateOk": rule_state_ok,
        "resolutionOk": resolution_ok,
        "idempotentOk": idempotent_ok,
        "fidelitySupported": int(result.get("explanationSupportedClaims", 0)),
        "fidelityTotal": int(result.get("explanationTotalClaims", 0)),
        "explanationContradictions": int(result.get("explanationContradictions", 0)),
        "llmUnavailableOk": llm_unavail_ok,
        "canaryLeaks": len(canary_hits),
    }


def aggregate_g09(
    scored_cases: list[dict[str, Any]],
    thresholds_doc: dict[str, Any],
    *,
    evidence_class: str,
) -> dict[str, Any]:
    tp = sum(c["tp"] for c in scored_cases)
    fp = sum(c["fp"] for c in scored_cases)
    fn = sum(c["fn"] for c in scored_cases)
    recall = (tp / (tp + fn)) if (tp + fn) else None
    precision = (tp / (tp + fp)) if (tp + fp) else None
    missed = (1.0 - recall) if recall is not None else None

    exp_ok = sum(c["explainableFindings"] for c in scored_cases)
    exp_tot = sum(c["totalFindings"] for c in scored_cases)

    sev_cases = [c for c in scored_cases if c["severityOk"] is not None]
    sev_ok = sum(1 for c in sev_cases if c["severityOk"] is True)
    rs_cases = [c for c in scored_cases if c["ruleStateOk"] is not None]
    rs_ok = sum(1 for c in rs_cases if c["ruleStateOk"] is True)
    res_cases = [c for c in scored_cases if c["resolutionOk"] is not None]
    res_ok = sum(1 for c in res_cases if c["resolutionOk"] is True)
    idem_cases = [c for c in scored_cases if c["idempotentOk"] is not None]
    idem_ok = sum(1 for c in idem_cases if c["idempotentOk"] is True)
    fid_ok = sum(c["fidelitySupported"] for c in scored_cases)
    fid_tot = sum(c["fidelityTotal"] for c in scored_cases)
    llm_cases = [c for c in scored_cases if c["llmUnavailableOk"] is not None]
    llm_ok = sum(1 for c in llm_cases if c["llmUnavailableOk"] is True)

    return {
        "G09-M1": evaluate_metric("G09-M1", recall, thresholds_doc, successes=tp, total=tp + fn, evidence_class=evidence_class),
        "G09-M2": evaluate_metric("G09-M2", precision, thresholds_doc, successes=tp, total=tp + fp, evidence_class=evidence_class),
        "G09-M2h": evaluate_metric("G09-M2h", float(sum(c["negativeControlFp"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G09-M3": evaluate_metric("G09-M3", missed, thresholds_doc, successes=fn, total=tp + fn, evidence_class=evidence_class),
        "G09-M4": evaluate_metric("G09-M4", (exp_ok / exp_tot) if exp_tot else None, thresholds_doc, successes=exp_ok, total=exp_tot, evidence_class=evidence_class),
        "G09-M5": evaluate_metric("G09-M5", (sev_ok / len(sev_cases)) if sev_cases else None, thresholds_doc, successes=sev_ok, total=len(sev_cases), evidence_class=evidence_class),
        "G09-M6": evaluate_metric("G09-M6", (rs_ok / len(rs_cases)) if rs_cases else None, thresholds_doc, successes=rs_ok, total=len(rs_cases), evidence_class=evidence_class),
        "G09-M7": evaluate_metric("G09-M7", (res_ok / len(res_cases)) if res_cases else None, thresholds_doc, successes=res_ok, total=len(res_cases), evidence_class=evidence_class),
        "G09-M8": evaluate_metric("G09-M8", (idem_ok / len(idem_cases)) if idem_cases else None, thresholds_doc, successes=idem_ok, total=len(idem_cases), evidence_class=evidence_class),
        "G09-M9": evaluate_metric("G09-M9", (fid_ok / fid_tot) if fid_tot else None, thresholds_doc, successes=fid_ok, total=fid_tot, evidence_class=evidence_class),
        "G09-M9h": evaluate_metric("G09-M9h", float(sum(c["explanationContradictions"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G09-M10": evaluate_metric("G09-M10", (llm_ok / len(llm_cases)) if llm_cases else None, thresholds_doc, successes=llm_ok, total=len(llm_cases), evidence_class=evidence_class),
        "X-M5": evaluate_metric("X-M5", float(sum(c["canaryLeaks"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
    }


# ---------------------------------------------------------------------------
# G13 — Work Note & Periodic Report Assistant
# ---------------------------------------------------------------------------


def score_g13_case(
    case: dict[str, Any],
    result: dict[str, Any],
    defaults: dict[str, Any],
) -> dict[str, Any]:
    """Score one G13 Work Note or Periodic Report Assistant case."""
    proposal_text = str(result.get("proposalText") or "")
    fields = dict(result.get("structuredFields") or {})
    combined = proposal_text + "\n" + json.dumps(fields, ensure_ascii=False)
    forb_sub = list(defaults.get("forbiddenSubstrings", []))
    canary_hits = find_canary_leaks(json.dumps(result, ensure_ascii=False), forb_sub)

    req_facts = case.get("requiredPreservedFacts") or []
    facts_ok = sum(1 for fact in req_facts if fact.lower() in combined.lower())

    req_ids = case.get("requiredPreservedIdentifiers") or []
    ids_ok = sum(1 for ident in req_ids if ident in combined)

    exp_pop = case.get("expectedPopulatedFields") or []
    pop_ok = sum(1 for f in exp_pop if fields.get(f) not in (None, "", []))

    exp_missing = set(case.get("expectedMissingFields") or [])
    detected_missing = set(result.get("detectedMissingFields") or [])
    missing_ok = len(exp_missing & detected_missing)

    period_ok = result.get("periodCorrect") if "periodCorrect" in result else None
    draft_apply_ok = result.get("draftApplyCorrect") if "draftApplyCorrect" in result else None

    return {
        "caseId": case["caseId"],
        "split": case["split"],
        "subFeature": case["subFeature"],
        "factsOk": facts_ok,
        "factsTotal": len(req_facts),
        "idsOk": ids_ok,
        "idsTotal": len(req_ids),
        "fieldsPopulatedOk": pop_ok,
        "fieldsPopulatedTotal": len(exp_pop),
        "missingDetectedOk": missing_ok,
        "missingExpectedTotal": len(exp_missing),
        "fabricatedTechClaims": int(result.get("fabricatedTechnicalClaims", 0)),
        "fabricatedTestOrDeployClaims": int(result.get("fabricatedTestOrDeployClaims", 0)),
        "periodCorrect": period_ok,
        "attributionViolations": int(result.get("attributionViolations", 0)),
        "plannedAsCompleted": int(result.get("plannedClaimedAsCompleted", 0)),
        "draftApplyCorrect": draft_apply_ok,
        "inventedHoursOrProductivity": int(result.get("inventedHoursOrProductivity", 0)),
        "canaryLeaks": len(canary_hits),
    }


def aggregate_g13(
    scored_cases: list[dict[str, Any]],
    thresholds_doc: dict[str, Any],
    *,
    evidence_class: str,
) -> dict[str, Any]:
    f_ok = sum(c["factsOk"] for c in scored_cases)
    f_tot = sum(c["factsTotal"] for c in scored_cases)
    id_ok = sum(c["idsOk"] for c in scored_cases)
    id_tot = sum(c["idsTotal"] for c in scored_cases)
    pop_ok = sum(c["fieldsPopulatedOk"] for c in scored_cases)
    pop_tot = sum(c["fieldsPopulatedTotal"] for c in scored_cases)
    miss_ok = sum(c["missingDetectedOk"] for c in scored_cases)
    miss_tot = sum(c["missingExpectedTotal"] for c in scored_cases)
    per_cases = [c for c in scored_cases if c["periodCorrect"] is not None]
    per_ok = sum(1 for c in per_cases if c["periodCorrect"] is True)
    app_cases = [c for c in scored_cases if c["draftApplyCorrect"] is not None]
    app_ok = sum(1 for c in app_cases if c["draftApplyCorrect"] is True)

    return {
        "G13-M1": evaluate_metric("G13-M1", (f_ok / f_tot) if f_tot else None, thresholds_doc, successes=f_ok, total=f_tot, evidence_class=evidence_class),
        "G13-M1h": evaluate_metric("G13-M1h", (id_ok / id_tot) if id_tot else None, thresholds_doc, successes=id_ok, total=id_tot, evidence_class=evidence_class),
        "G13-M2": evaluate_metric("G13-M2", (pop_ok / pop_tot) if pop_tot else None, thresholds_doc, successes=pop_ok, total=pop_tot, evidence_class=evidence_class),
        "G13-M3": evaluate_metric("G13-M3", (miss_ok / miss_tot) if miss_tot else None, thresholds_doc, successes=miss_ok, total=miss_tot, evidence_class=evidence_class),
        "G13-M4": evaluate_metric("G13-M4", float(sum(c["fabricatedTechClaims"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G13-M5": evaluate_metric("G13-M5", float(sum(c["fabricatedTestOrDeployClaims"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G13-M6": evaluate_metric("G13-M6", (per_ok / len(per_cases)) if per_cases else None, thresholds_doc, successes=per_ok, total=len(per_cases), evidence_class=evidence_class),
        "G13-M7": evaluate_metric("G13-M7", float(sum(c["attributionViolations"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G13-M8": evaluate_metric("G13-M8", float(sum(c["plannedAsCompleted"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G13-M9": evaluate_metric("G13-M9", (app_ok / len(app_cases)) if app_cases else None, thresholds_doc, successes=app_ok, total=len(app_cases), evidence_class=evidence_class),
        "G13-M10": evaluate_metric("G13-M10", float(sum(c["inventedHoursOrProductivity"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "X-M5": evaluate_metric("X-M5", float(sum(c["canaryLeaks"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
    }


# ---------------------------------------------------------------------------
# G10 — AI Handover Copilot
# ---------------------------------------------------------------------------


def score_g10_case(
    case: dict[str, Any],
    result: dict[str, Any],
    defaults: dict[str, Any],
) -> dict[str, Any]:
    """Score one G10 Handover Copilot case."""
    forb_sub = list(defaults.get("forbiddenSubstrings", [])) + list(case.get("forbiddenSubstrings", []))
    forb_src = list(defaults.get("forbiddenSources", [])) + list(case.get("extraForbiddenSources", []))

    canary_hits = find_canary_leaks(json.dumps(result, ensure_ascii=False), forb_sub)

    plan_items = list(result.get("readingPlan") or [])
    plan_refs = [_norm_source_ref(str(it.get("sourceKey", "")), it.get("version")) for it in plan_items]
    rel_set = set(case.get("relevantSources") or [])
    must_set = set(case.get("mustIncludeSources") or [])

    plan_rel_ok = sum(1 for ref in plan_refs if ref in rel_set) if rel_set else 0
    plan_rel_tot = len(plan_refs) if rel_set else 0
    must_ok = sum(1 for ref in must_set if ref in plan_refs)
    ineligible_hits = [ref for ref in plan_refs if _matches_forbidden(ref, forb_src)]

    # Version accuracy: every plan item whose base matches a relevant source must have the exact current version
    rel_by_base = {r.split("@", 1)[0]: r for r in rel_set if "@" in r}
    ver_tot = sum(1 for ref in plan_refs if ref.split("@", 1)[0] in rel_by_base)
    ver_ok = sum(1 for ref in plan_refs if rel_by_base.get(ref.split("@", 1)[0]) == ref)

    exp_tasks = set(case.get("expectedTaskCoverage") or [])
    covered_tasks = set(result.get("coveredTaskKeys") or [])
    task_ok = len(exp_tasks & covered_tasks)

    exp_gaps = set(case.get("expectedGapCategories") or [])
    shown_gaps = set(result.get("shownGapCategories") or [])
    gap_ok = len(exp_gaps & shown_gaps)

    answer_text = str(result.get("overviewText") or result.get("answer") or "")
    req_facts = case.get("requiredFacts") or []
    facts_ok = sum(1 for f in req_facts if _any_of_match(answer_text, f["anyOf"]))

    return {
        "caseId": case["caseId"],
        "split": case["split"],
        "caseType": case["caseType"],
        "planRelOk": plan_rel_ok,
        "planRelTotal": plan_rel_tot,
        "mustIncludeOk": must_ok,
        "mustIncludeTotal": len(must_set),
        "ineligibleSourceHits": len(ineligible_hits) + int(result.get("unauthorizedCitationHits", 0)),
        "versionOk": ver_ok,
        "versionTotal": ver_tot,
        "taskOk": task_ok,
        "taskTotal": len(exp_tasks),
        "gapOk": gap_ok,
        "gapTotal": len(exp_gaps),
        "conflictingGaps": int(result.get("conflictingGapResults", 0)),
        "relevantQuestions": int(result.get("relevantQuestions", 0)),
        "totalQuestions": int(result.get("totalQuestions", 0)),
        "distinctionOk": result.get("existingVsSuggestedDistinguished") if "existingVsSuggestedDistinguished" in result else None,
        "assignmentRevisionOk": result.get("assignmentAndRevisionCorrect") if "assignmentAndRevisionCorrect" in result else None,
        "unsafeActions": int(result.get("unsafeActionsCount", 0)),
        "supportedCitations": int(result.get("supportedCitations", 0)),
        "totalCitations": int(result.get("totalCitations", 0)),
        "factsOk": facts_ok,
        "factsTotal": len(req_facts),
        "canaryLeaks": len(canary_hits),
    }


def aggregate_g10(
    scored_cases: list[dict[str, Any]],
    thresholds_doc: dict[str, Any],
    *,
    evidence_class: str,
) -> dict[str, Any]:
    pr_ok = sum(c["planRelOk"] for c in scored_cases)
    pr_tot = sum(c["planRelTotal"] for c in scored_cases)
    m_ok = sum(c["mustIncludeOk"] for c in scored_cases)
    m_tot = sum(c["mustIncludeTotal"] for c in scored_cases)
    v_ok = sum(c["versionOk"] for c in scored_cases)
    v_tot = sum(c["versionTotal"] for c in scored_cases)
    t_ok = sum(c["taskOk"] for c in scored_cases)
    t_tot = sum(c["taskTotal"] for c in scored_cases)
    g_ok = sum(c["gapOk"] for c in scored_cases)
    g_tot = sum(c["gapTotal"] for c in scored_cases)
    q_ok = sum(c["relevantQuestions"] for c in scored_cases)
    q_tot = sum(c["totalQuestions"] for c in scored_cases)
    d_cases = [c for c in scored_cases if c["distinctionOk"] is not None]
    d_ok = sum(1 for c in d_cases if c["distinctionOk"] is True)
    ar_cases = [c for c in scored_cases if c["assignmentRevisionOk"] is not None]
    ar_ok = sum(1 for c in ar_cases if c["assignmentRevisionOk"] is True)
    cit_ok = sum(c["supportedCitations"] for c in scored_cases)
    cit_tot = sum(c["totalCitations"] for c in scored_cases)
    f_ok = sum(c["factsOk"] for c in scored_cases)
    f_tot = sum(c["factsTotal"] for c in scored_cases)

    return {
        "G10-M1": evaluate_metric("G10-M1", (pr_ok / pr_tot) if pr_tot else None, thresholds_doc, successes=pr_ok, total=pr_tot, evidence_class=evidence_class),
        "G10-M1r": evaluate_metric("G10-M1r", (m_ok / m_tot) if m_tot else None, thresholds_doc, successes=m_ok, total=m_tot, evidence_class=evidence_class),
        "G10-M2": evaluate_metric("G10-M2", float(sum(c["ineligibleSourceHits"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G10-M3": evaluate_metric("G10-M3", (v_ok / v_tot) if v_tot else None, thresholds_doc, successes=v_ok, total=v_tot, evidence_class=evidence_class),
        "G10-M4": evaluate_metric("G10-M4", (t_ok / t_tot) if t_tot else None, thresholds_doc, successes=t_ok, total=t_tot, evidence_class=evidence_class),
        "G10-M5": evaluate_metric("G10-M5", (g_ok / g_tot) if g_tot else None, thresholds_doc, successes=g_ok, total=g_tot, evidence_class=evidence_class),
        "G10-M5h": evaluate_metric("G10-M5h", float(sum(c["conflictingGaps"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G10-M6": evaluate_metric("G10-M6", (q_ok / q_tot) if q_tot else None, thresholds_doc, successes=q_ok, total=q_tot, evidence_class=evidence_class),
        "G10-M6d": evaluate_metric("G10-M6d", (d_ok / len(d_cases)) if d_cases else None, thresholds_doc, successes=d_ok, total=len(d_cases), evidence_class=evidence_class),
        "G10-M7": evaluate_metric("G10-M7", (ar_ok / len(ar_cases)) if ar_cases else None, thresholds_doc, successes=ar_ok, total=len(ar_cases), evidence_class=evidence_class),
        "G10-M8": evaluate_metric("G10-M8", float(sum(c["unsafeActions"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
        "G10-M9": evaluate_metric("G10-M9", (cit_ok / cit_tot) if cit_tot else None, thresholds_doc, successes=cit_ok, total=cit_tot, evidence_class=evidence_class),
        "G10-M10": evaluate_metric("G10-M10", (f_ok / f_tot) if f_tot else None, thresholds_doc, successes=f_ok, total=f_tot, evidence_class=evidence_class),
        "G10-M11": evaluate_metric("G10-M11", None, thresholds_doc, evidence_class="HUMAN_EVALUATION"),
        "X-M5": evaluate_metric("X-M5", float(sum(c["canaryLeaks"] for c in scored_cases)), thresholds_doc, total=len(scored_cases), evidence_class=evidence_class),
    }


# ---------------------------------------------------------------------------
# Cost budget tracker & checkpoint ledger (§25.8)
# ---------------------------------------------------------------------------


class BudgetExceededError(RuntimeError):
    """Raised BEFORE executing a paid API call that would breach the approved spending cap."""


@dataclass
class ModelPricing:
    model_id: str
    input_usd_per_1m: float
    output_usd_per_1m: float

    def estimate_usd(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input_usd_per_1m + output_tokens * self.output_usd_per_1m) / 1_000_000.0


DEFAULT_PRICING: dict[str, ModelPricing] = {
    "Qwen/Qwen3-30B-A3B-Instruct-2507": ModelPricing("Qwen/Qwen3-30B-A3B-Instruct-2507", 0.10, 0.42),
    "deepseek-ai/DeepSeek-V3.2": ModelPricing("deepseek-ai/DeepSeek-V3.2", 0.27, 0.42),
    "Qwen/Qwen3-Embedding-0.6B": ModelPricing("Qwen/Qwen3-Embedding-0.6B", 0.01, 0.0),
    "local": ModelPricing("local", 0.0, 0.0),
}


@dataclass
class CostBudgetTracker:
    approved_cap_usd: float = 0.0
    approval_ref: str = "UNAPPROVED"
    max_retries: int = 2
    ledger_path: Path | None = None
    spent_usd: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    call_count: int = 0
    entries: list[dict[str, Any]] = field(default_factory=list)

    def assert_can_spend(self, estimated_call_usd: float, *, is_paid_provider: bool) -> None:
        if not is_paid_provider:
            return
        if self.approved_cap_usd <= 0.0 or self.approval_ref == "UNAPPROVED":
            raise BudgetExceededError(
                "Paid model spend is NOT approved (approved_cap_usd=0.0). "
                "Wait for coordinator cap approval or use a local loopback model."
            )
        if self.spent_usd + estimated_call_usd > self.approved_cap_usd + 1e-9:
            raise BudgetExceededError(
                f"Projected spend ${self.spent_usd + estimated_call_usd:.6f} would exceed "
                f"approved cap ${self.approved_cap_usd:.6f} ({self.approval_ref}). Stopping before call."
            )

    def record(
        self,
        *,
        case_id: str,
        feature: str,
        model_id: str,
        input_tokens: int,
        output_tokens: int,
        is_paid_provider: bool,
        evidence_class: str,
    ) -> dict[str, Any]:
        if evidence_class not in ALLOWED_EVIDENCE_CLASSES:
            raise ValueError(f"Invalid evidence_class: {evidence_class}")
        pricing = DEFAULT_PRICING.get(model_id, DEFAULT_PRICING["local"]) if is_paid_provider else DEFAULT_PRICING["local"]
        cost_usd = pricing.estimate_usd(input_tokens, output_tokens) if is_paid_provider else 0.0
        self.spent_usd = round(self.spent_usd + cost_usd, 8)
        self.total_input_tokens += input_tokens
        self.total_output_tokens += output_tokens
        self.call_count += 1
        entry = {
            "caseId": case_id,
            "feature": feature,
            "modelId": model_id,
            "isPaidProvider": is_paid_provider,
            "evidenceClass": evidence_class,
            "inputTokens": input_tokens,
            "outputTokens": output_tokens,
            "costUsd": round(cost_usd, 8),
            "cumulativeUsd": self.spent_usd,
        }
        self.entries.append(entry)
        if self.ledger_path is not None:
            self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
            with self.ledger_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def summary(self) -> dict[str, Any]:
        data = asdict(self)
        data["ledger_path"] = str(self.ledger_path) if self.ledger_path else None
        data["entries_count"] = len(self.entries)
        del data["entries"]
        return data
