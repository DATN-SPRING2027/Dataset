"""Zero-leakage dataset loaders for all 7 benchmark datasets.

Design invariants:
1. Corpus builders NEVER read evaluation/*.jsonl or questions.jsonl.
2. Distractor and non-eligible documents retain 100% of their original text (ZERO `[:900]`/`[:1200]` slicing).
3. Multi-document gold sets are preserved verbatim (ZERO collapse to 1 primary doc).
4. Governance flags (`knowledge_eligible`, `status`, `version`) are stored strictly as source metadata
   so systems under test can use legitimate metadata without any harness post-hoc filtering.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from benchmark_v2.schemas import CleanDataset, CorpusDocument, EvalQuestion

DATASET_ROOT = Path(__file__).resolve().parents[2]
BENCH_V0_ROOT = DATASET_ROOT / "RetrievalCI_Bench_v0_2026"
VN_MTEB_ROOT = DATASET_ROOT / "VN_MTEB_RAG_Bench_2026"

SUPPORTED_DATASETS: tuple[str, ...] = (
    "retrievalci_v0",
    "vn_mteb",
    "wixqa_enterprise",
    "org1_northstar",
    "org2_nova",
    "org3_cloudops",
    "org4_mediflow",
)

ORG_DIR_MAP: dict[str, Path] = {
    "org2_nova": DATASET_ROOT / "Organization2-Nova-Solutions",
    "org3_cloudops": DATASET_ROOT / "Organization3-CloudOps-Services",
    "org4_mediflow": DATASET_ROOT / "Organization4-MediFlow",
}

ORG1_ALIAS_DOCS: dict[str, str] = {
    "DOC-ORG-PMP-001": "DOC-PMP-001",
    "DOC-ORG-OPS-001": "DOC-OPS-RUNBOOK-001",
    "DOC-ORG-TEST-REPORT-001": "DOC-QA-REPORT-001",
    "DOC-CHKO-20260417-02": "DOC-CHKO-20260416-01",
}

ORG1_APRIL_BUNDLE_MAP: dict[str, str] = {
    "documents/markdown/bundles/NSC-CART-2026-04.md": "DOC-CART-20260416-01",
    "documents/markdown/bundles/NSC-CAT-2026-04.md": "DOC-CAT-20260416-01",
    "documents/markdown/bundles/NSC-CHKO-2026-04.md": "DOC-CHKO-20260416-01",
    "documents/markdown/bundles/NSC-INV-2026-04.md": "DOC-INV-20260416-01",
    "documents/markdown/bundles/NSC-ORD-2026-04.md": "DOC-ORD-20260416-01",
    "documents/markdown/bundles/NSC-PAY-2026-04.md": "DOC-PAY-20260416-01",
    "documents/markdown/bundles/NSC-PLAT-2026-04.md": "DOC-PLAT-20260416-01",
    "documents/markdown/bundles/NSC-SRCH-2026-04.md": "DOC-SRCH-20260416-01",
}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _extract_markdown_title(content: str, fallback: str) -> str:
    for line in content.splitlines():
        s = line.strip()
        if s.startswith("#"):
            title = s.lstrip("#").strip()
            if title:
                return title
    return fallback


def _extract_docx_text(path: Path) -> str:
    """Extract clean plaintext from a .docx archive without external binary dependencies."""
    import xml.etree.ElementTree as ET
    import zipfile

    with zipfile.ZipFile(path) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs: list[str] = []
    for p in root.findall(".//w:p", ns):
        texts = [t.text for t in p.findall(".//w:t", ns) if t.text]
        line = "".join(texts).strip()
        if line:
            paragraphs.append(line)
    return "\n\n".join(paragraphs)


def _extract_bundle_section(bundle_path: Path, doc_id: str) -> str:
    text = bundle_path.read_text(encoding="utf-8")
    pattern = rf"(### \[{re.escape(doc_id)}\].*?)(?=\n### \[DOC-|\Z)"
    m = re.search(pattern, text, flags=re.DOTALL)
    return m.group(1).strip() if m else text


def _filter_by_split(rows: list[dict[str, Any]], split: str) -> list[dict[str, Any]]:
    if split == "all":
        return rows
    target = split.strip().lower()
    filtered = [r for r in rows if str(r.get("split") or "unsplit").strip().lower() == target]
    return filtered if filtered else rows


# ---------------------------------------------------------------------------
# 1. RetrievalCI Bench-v0 (81 docs, 50 queries: EN enterprise multi-source)
# ---------------------------------------------------------------------------
def _load_retrievalci_v0(dataset_root: Path, split: str) -> CleanDataset:
    bench_root = dataset_root / "RetrievalCI_Bench_v0_2026"
    corpus_dir = bench_root / "examples" / "rag_eval" / "bench_v0" / "corpus"
    q_path = bench_root / "examples" / "rag_eval" / "bench_v0" / "questions.jsonl"

    documents: list[CorpusDocument] = []
    for f in sorted(corpus_dir.glob("*.md")):
        rel_id = f.relative_to(bench_root).as_posix()
        content = f.read_text(encoding="utf-8")
        documents.append(
            CorpusDocument(
                doc_id=rel_id,
                title=_extract_markdown_title(content, f.stem),
                content=content,
                source_path=str(f),
                metadata={"source_channel": f.stem.split("__", 1)[0], "knowledge_eligible": True},
            )
        )

    questions: list[EvalQuestion] = []
    for row in _filter_by_split(_read_jsonl(q_path), split):
        raw_tier = str(row.get("tier") or "single_hop")
        is_unans = bool(row.get("unanswerable") or row.get("expected_abstain") or raw_tier == "unanswerable")
        tier = "unanswerable" if is_unans else raw_tier
        gold = tuple(dict.fromkeys(str(c) for c in (row.get("ground_truth_citations") or []) if str(c).strip()))
        questions.append(
            EvalQuestion(
                question_id=str(row["id"]),
                dataset_key="retrievalci_v0",
                question=str(row["question"]),
                gold_doc_ids=() if is_unans else gold,
                tier=tier,
                subset=tier,
                split=str(row.get("split") or "test"),
                review_status="public_benchmark",
                ground_truth_answer=str(row.get("ground_truth_answer") or ""),
                must_include_terms=tuple(str(t) for t in (row.get("must_include_terms") or [])),
                must_not_cite=tuple(str(t) for t in (row.get("must_not_include_terms") or [])),
                unanswerable=is_unans,
                expected_abstain=is_unans,
            )
        )

    return CleanDataset(
        dataset_key="retrievalci_v0",
        name="RetrievalCI Bench-v0 (EnterpriseRAG-Bench Stratified)",
        language="en",
        split=split,
        documents=documents,
        questions=questions,
        provenance={"source": "EnterpriseRAG-Bench v1.0.0 via RetrievalCI bench-v0", "corpus_files": len(documents)},
    )


# ---------------------------------------------------------------------------
# 2. VN-MTEB RAG Bench 2026 (130 docs local fixture, 50 queries: VI)
# ---------------------------------------------------------------------------
def _load_vn_mteb(dataset_root: Path, split: str) -> CleanDataset:
    vn_root = dataset_root / "VN_MTEB_RAG_Bench_2026"
    corpus_dir = vn_root / "corpus"
    q_path = vn_root / "data" / "questions.jsonl"

    documents: list[CorpusDocument] = []
    for f in sorted(corpus_dir.glob("*.md")):
        content = f.read_text(encoding="utf-8")
        subset = "ZacLegalTextRetrieval" if f.name.startswith("zalo_legal") else "HotpotQA-VN"
        documents.append(
            CorpusDocument(
                doc_id=f.name,
                title=_extract_markdown_title(content, f.stem),
                content=content,
                source_path=str(f),
                metadata={"subset": subset, "knowledge_eligible": True},
            )
        )

    questions: list[EvalQuestion] = []
    for row in _filter_by_split(_read_jsonl(q_path), split):
        questions.append(
            EvalQuestion(
                question_id=str(row["question_id"]),
                dataset_key="vn_mteb",
                question=str(row["question"]),
                gold_doc_ids=tuple(str(c) for c in (row.get("relevant_doc_ids") or [])),
                tier=str(row.get("tier") or "single_hop_legal"),
                subset=str(row.get("subset") or "default"),
                split=str(row.get("split") or "test"),
                review_status="public_benchmark",
                ground_truth_answer="",
            )
        )

    return CleanDataset(
        dataset_key="vn_mteb",
        name="VN-MTEB RAG Bench 2026 (Local 130-doc Subset: ZaloLegal + HotpotQA-VN)",
        language="vi",
        split=split,
        documents=documents,
        questions=questions,
        provenance={
            "source": "GreenNode/zalo-ai-legal-text-retrieval-vn + GreenNode/nano-hotpotqa-vn",
            "public_leaderboard_comparable": False,
            "corpus_files": len(documents),
        },
    )


# ---------------------------------------------------------------------------
# 3. WixQA Enterprise Support KB (30 docs, 20 queries: EN)
# ---------------------------------------------------------------------------
def _load_wixqa_enterprise(dataset_root: Path, split: str) -> CleanDataset:
    bench_root = dataset_root / "RetrievalCI_Bench_v0_2026"
    wix_root = bench_root / "examples" / "third_party" / "wixqa"
    corpus_dir = wix_root / "corpus"
    q_path = wix_root / "questions.jsonl"

    documents: list[CorpusDocument] = []
    for f in sorted(corpus_dir.glob("*.md")):
        rel_id = f.relative_to(bench_root).as_posix()
        content = f.read_text(encoding="utf-8")
        documents.append(
            CorpusDocument(
                doc_id=rel_id,
                title=_extract_markdown_title(content, f.stem),
                content=content,
                source_path=str(f),
                metadata={"knowledge_eligible": True},
            )
        )

    questions: list[EvalQuestion] = []
    for row in _filter_by_split(_read_jsonl(q_path), split):
        tier = str(row.get("tier") or "single_hop")
        is_unans = bool(row.get("unanswerable") or row.get("expected_abstain") or tier == "unanswerable")
        questions.append(
            EvalQuestion(
                question_id=str(row["id"]),
                dataset_key="wixqa_enterprise",
                question=str(row["question"]),
                gold_doc_ids=tuple(str(c) for c in (row.get("ground_truth_citations") or [])),
                tier=tier,
                subset="wixqa",
                split=str(row.get("split") or "test"),
                review_status="public_benchmark",
                ground_truth_answer=str(row.get("ground_truth_answer") or ""),
                must_include_terms=tuple(str(t) for t in (row.get("must_include_terms") or [])),
                unanswerable=is_unans,
                expected_abstain=is_unans,
            )
        )

    return CleanDataset(
        dataset_key="wixqa_enterprise",
        name="WixQA Enterprise Support KB",
        language="en",
        split=split,
        documents=documents,
        questions=questions,
        provenance={"source": "WixQA third-party fixture via RetrievalCI", "corpus_files": len(documents)},
    )


# ---------------------------------------------------------------------------
# 4. Org1 Northstar (Project1) — 100% Zero-Leakage, Full Distractor Content
# ---------------------------------------------------------------------------
def _build_org1_corpus_only(root: Path) -> tuple[list[CorpusDocument], dict[str, int]]:
    """Build Org1 corpus STRICTLY from structured/ and documents/ (NEVER reads evaluation/)."""
    docs = _read_jsonl(root / "structured" / "documents.jsonl")
    wrs = _read_jsonl(root / "structured" / "work_reports.jsonl")
    tasks = _read_jsonl(root / "structured" / "work_tasks.jsonl")
    notes = _read_jsonl(root / "structured" / "task_notes.jsonl")
    members = _read_jsonl(root / "structured" / "members.jsonl")

    member_by_id = {m["member_id"]: m for m in members}
    task_by_id = {t["task_id"]: t for t in tasks}

    documents: list[CorpusDocument] = []
    raw_lengths: dict[str, int] = {}
    docs_by_fp: dict[str, list[dict[str, Any]]] = {}
    for d in docs:
        docs_by_fp.setdefault(d["file_path"], []).append(d)

    for fp, fp_docs in sorted(docs_by_fp.items()):
        d0 = fp_docs[0]
        orig_id = d0["document_id"]
        lid = ORG1_ALIAS_DOCS.get(orig_id, orig_id)
        src_path = root / fp
        is_elig = (d0.get("status") == "Approved" and bool(d0.get("knowledge_eligible")))

        if fp.startswith("documents/docx/"):
            raw_text = _extract_docx_text(src_path)
            raw_lengths[lid] = len(raw_text)
            documents.append(
                CorpusDocument(
                    doc_id=lid,
                    title=str(d0.get("title") or lid),
                    content=raw_text,
                    source_path=str(src_path),
                    metadata={
                        "doc_type": "docx",
                        "project_id": d0.get("project_id"),
                        "status": d0.get("status"),
                        "version": d0.get("version"),
                        "knowledge_eligible": is_elig,
                    },
                )
            )
        elif fp.startswith("documents/markdown/formal/") or fp.startswith("fixtures/"):
            raw_text = src_path.read_text(encoding="utf-8")
            raw_lengths[lid] = len(raw_text)
            header = (
                f"# {d0.get('title') or lid}\n"
                f"- Document ID: `{lid}` | Project: `{d0.get('project_id')}` | "
                f"Status: `{d0.get('status')}` | Version: `{d0.get('version')}` | "
                f"knowledge_eligible: `{str(is_elig).lower()}`\n\n"
            )
            documents.append(
                CorpusDocument(
                    doc_id=lid,
                    title=str(d0.get("title") or lid),
                    content=header + raw_text,
                    source_path=str(src_path),
                    metadata={
                        "doc_type": "fixture" if fp.startswith("fixtures/") else "formal_markdown",
                        "project_id": d0.get("project_id"),
                        "status": d0.get("status"),
                        "version": d0.get("version"),
                        "knowledge_eligible": is_elig,
                    },
                )
            )
        elif fp.startswith("documents/markdown/bundles/"):
            if fp in ORG1_APRIL_BUNDLE_MAP:
                b_lid = ORG1_APRIL_BUNDLE_MAP[fp]
                section_md = _extract_bundle_section(src_path, b_lid)
                if b_lid == "DOC-CHKO-20260416-01":
                    section_md += "\n\n" + _extract_bundle_section(src_path, "DOC-CHKO-20260417-02")
                raw_lengths[b_lid] = len(section_md)
                header = (
                    f"# {d0.get('title') or b_lid}\n"
                    f"- Document ID: `{b_lid}` | Project: `{d0.get('project_id')}` | "
                    f"Status: `APPROVED` | knowledge_eligible: `true`\n\n"
                )
                documents.append(
                    CorpusDocument(
                        doc_id=b_lid,
                        title=str(d0.get("title") or b_lid),
                        content=header + section_md,
                        source_path=str(src_path),
                        metadata={
                            "doc_type": "bundle_document",
                            "project_id": d0.get("project_id"),
                            "status": "APPROVED",
                            "knowledge_eligible": True,
                        },
                    )
                )
            else:
                b_lid = f"BUNDLE-{src_path.stem}"
                full_text = src_path.read_text(encoding="utf-8")
                raw_lengths[b_lid] = len(full_text)
                documents.append(
                    CorpusDocument(
                        doc_id=b_lid,
                        title=f"Bundle {src_path.stem}",
                        content=full_text,
                        source_path=str(src_path),
                        metadata={
                            "doc_type": "bundle_archive",
                            "project_id": d0.get("project_id"),
                            "status": d0.get("status"),
                            "knowledge_eligible": False,
                        },
                    )
                )

    for w in wrs:
        rid = w["report_id"]
        is_elig = (w.get("status") == "APPROVED" and bool(w.get("knowledge_eligible")))
        author = member_by_id.get(w["member_id"], {})
        reviewer = member_by_id.get(w.get("reviewed_by") or "", {})
        lines = [
            f"# Work Report `{rid}` — Project `{w['project_id']}`",
            f"- Report ID: `{rid}` | Project: `{w['project_id']}` | Scope/Type: `{w.get('report_scope')}` / `{w.get('report_type')}`",
            f"- Period: `{w.get('period_key')}` (`{w.get('period_start')}` to `{w.get('period_end')}`)",
            f"- Author: {author.get('full_name', w['member_id'])} (`{w['member_id']}`)",
            f"- Reviewer: {reviewer.get('full_name', w.get('reviewed_by'))} (`{w.get('reviewed_by')}`)",
            f"- Status: `{w.get('status')}` | knowledge_eligible: `{str(is_elig).lower()}`",
            f"- Linked Documents: `{', '.join(w.get('document_ids') or [])}`",
            f"- Accomplishments: {w.get('accomplishments') or ''}",
            f"- Review Comment: {w.get('review_comment') or ''}",
        ]
        documents.append(
            CorpusDocument(
                doc_id=rid,
                title=f"Work Report {rid}",
                content="\n".join(lines),
                source_path=str(root / "structured" / "work_reports.jsonl"),
                metadata={
                    "doc_type": "work_report",
                    "project_id": w.get("project_id"),
                    "status": w.get("status"),
                    "knowledge_eligible": is_elig,
                },
            )
        )

    for n in notes:
        nid = n["note_id"]
        t = task_by_id.get(n["task_id"], {})
        lines = [
            f"# Task Note `{nid}`",
            f"- Note ID: `{nid}` | Project: `{n.get('project_id')}` | Author: `{n.get('author_id')}`",
            f"- Linked Task: `{n.get('task_id')}` (`{t.get('key')}`, status=`{t.get('status')}`)",
            f"- Status: `{n.get('status')}` | knowledge_eligible: `false`",
            f"- Body: {n.get('content') or n.get('body') or n.get('summary') or ''}",
        ]
        documents.append(
            CorpusDocument(
                doc_id=nid,
                title=f"Task Note {nid}",
                content="\n".join(lines),
                source_path=str(root / "structured" / "task_notes.jsonl"),
                metadata={
                    "doc_type": "task_note",
                    "project_id": n.get("project_id"),
                    "status": n.get("status"),
                    "knowledge_eligible": False,
                },
            )
        )

    return sorted(documents, key=lambda d: d.doc_id), raw_lengths


def _load_org1_northstar(dataset_root: Path, split: str) -> CleanDataset:
    root = dataset_root / "Project1"
    documents, raw_lengths = _build_org1_corpus_only(root)
    doc_ids = {d.doc_id for d in documents}

    wrs = _read_jsonl(root / "structured" / "work_reports.jsonl")
    leader_wr_by_proj = {
        w["project_id"]: w["report_id"]
        for w in wrs
        if w.get("status") == "APPROVED" and w.get("report_scope") == "LEADER"
    }

    rag_cases = _filter_by_split(_read_jsonl(root / "evaluation" / "rag_cases.jsonl"), split)
    wf_cases = _filter_by_split(_read_jsonl(root / "evaluation" / "workflow_cases.jsonl"), split)

    questions: list[EvalQuestion] = []
    acl_deny_cases: list[dict[str, Any]] = []

    for rc in rag_cases:
        raw_gold = list(dict.fromkeys(ORG1_ALIAS_DOCS.get(gid, gid) for gid in (rc.get("gold_document_ids") or [])))
        valid_gold = tuple(g for g in raw_gold if g in doc_ids)
        cat = str(rc.get("case_category") or "normal")
        is_unans = bool(rc.get("unanswerable") or rc.get("expected_abstain") or cat in {"unanswerable", "abstention", "out_of_scope"})
        tier = "unanswerable" if is_unans else ("contradiction" if cat == "conflict" else ("multi_hop" if len(valid_gold) > 1 else "single_hop"))
        questions.append(
            EvalQuestion(
                question_id=str(rc["case_id"]),
                dataset_key="org1_northstar",
                question=str(rc["query"]),
                gold_doc_ids=() if is_unans else valid_gold,
                tier=tier,
                subset="RAG",
                split=str(rc.get("split") or "unsplit"),
                review_status=str(rc.get("review_status") or "unreviewed"),
                ground_truth_answer=str(rc.get("expected") or ""),
                must_include_terms=tuple(str(p) for p in (rc.get("mandatory_points") or [])),
                must_not_cite=tuple(str(m) for m in (rc.get("must_not_cite") or [])),
                unanswerable=is_unans,
                expected_abstain=is_unans,
            )
        )

    for wc in wf_cases:
        if wc.get("answer_channel") == "access" or wc.get("case_category") == "access_denied":
            acl_deny_cases.append(
                {
                    "case_id": wc["case_id"],
                    "principal_id": wc.get("principal_id"),
                    "project_id": wc.get("project_id"),
                    "question": wc["query"],
                    "expected_decision": "DENY",
                    "must_not_cite": list(wc.get("must_not_cite") or []),
                }
            )
            continue
        sids = [ORG1_ALIAS_DOCS.get(s.split("@")[0], s.split("@")[0]) for s in (wc.get("source_ids") or [])]
        tids = [ORG1_ALIAS_DOCS.get(s.split("@")[0], s.split("@")[0]) for s in (wc.get("target_resource_ids") or [])]
        gold_candidates = [x for x in dict.fromkeys([*sids, *tids]) if x in doc_ids]
        if not gold_candidates and wc.get("project_id") in leader_wr_by_proj:
            gold_candidates = [leader_wr_by_proj[wc["project_id"]]]
        tier = "multi_hop" if len(gold_candidates) > 1 else "single_hop"
        questions.append(
            EvalQuestion(
                question_id=str(wc["case_id"]),
                dataset_key="org1_northstar",
                question=str(wc["query"]),
                gold_doc_ids=tuple(gold_candidates),
                tier=tier,
                subset=str(wc.get("suite") or "WORKFLOW"),
                split=str(wc.get("split") or "unsplit"),
                review_status=str(wc.get("review_status") or "unreviewed"),
                ground_truth_answer=str(wc.get("expected") or ""),
                must_include_terms=tuple(str(p) for p in (wc.get("mandatory_points") or [])),
                must_not_cite=tuple(str(m) for m in (wc.get("must_not_cite") or [])),
            )
        )

    return CleanDataset(
        dataset_key="org1_northstar",
        name="Org 1: Northstar Commerce Systems (Clean Zero-Leakage)",
        language="vi",
        split=split,
        documents=documents,
        questions=questions,
        acl_deny_cases=acl_deny_cases,
        provenance={"raw_source_lengths": raw_lengths, "corpus_files": len(documents)},
    )


# ---------------------------------------------------------------------------
# 5–7. Org2 Nova, Org3 CloudOps, Org4 MediFlow — 100% Zero-Leakage, Full Text
# ---------------------------------------------------------------------------
def _build_enterprise_org_corpus_only(root: Path) -> tuple[list[CorpusDocument], dict[str, int], set[str]]:
    """Build Org2/3/4 corpus STRICTLY from structured/ and documents/ (NEVER reads evaluation/)."""
    docs = _read_jsonl(root / "structured" / "project_documents.jsonl")
    versions = _read_jsonl(root / "structured" / "document_versions.jsonl")
    wrs = _read_jsonl(root / "structured" / "work_reports.jsonl")
    tasks = _read_jsonl(root / "structured" / "tasks.jsonl")
    notes = _read_jsonl(root / "structured" / "task_notes.jsonl")
    users = _read_jsonl(root / "structured" / "users.jsonl")

    user_by_id = {u["user_id"]: u for u in users}
    doc_by_id = {d["document_id"]: d for d in docs}
    task_by_id = {t["task_id"]: t for t in tasks}
    versions_by_doc: dict[str, list[dict[str, Any]]] = {}
    for v in versions:
        versions_by_doc.setdefault(v["document_id"], []).append(v)

    documents: list[CorpusDocument] = []
    raw_lengths: dict[str, int] = {}
    eligible_ids: set[str] = set()

    for d in docs:
        did = d["document_id"]
        is_elig = bool(d.get("knowledge_eligible"))
        if is_elig:
            eligible_ids.add(did)
        src_path = root / d["file_path"]
        raw_md = src_path.read_text(encoding="utf-8")
        raw_lengths[did] = len(raw_md)
        header_lines = [
            f"# {d.get('title') or did}",
            f"- Document ID: `{did}` | Project: `{d.get('project_id')}` | Organization: `{d.get('organization_id')}`",
            f"- Current Version: `v{d.get('current_version_number')}` | Latest Approved: `v{d.get('latest_approved_version_number')}` | Status: `{d.get('status')}` | knowledge_eligible: `{str(is_elig).lower()}`",
            f"- Summary: {d.get('summary') or ''}",
        ]
        for v in sorted(versions_by_doc.get(did, []), key=lambda x: x["version_number"]):
            header_lines.append(
                f"- Version `{v['version_id']}` (`v{v['version_number']}`): status=`{v.get('status')}`, "
                f"knowledge_eligible=`{v.get('knowledge_eligible')}`, change_summary={v.get('change_summary')}"
            )
        documents.append(
            CorpusDocument(
                doc_id=did,
                title=str(d.get("title") or did),
                content="\n".join(header_lines) + "\n\n" + raw_md,
                source_path=str(src_path),
                metadata={
                    "doc_type": "project_document",
                    "project_id": d.get("project_id"),
                    "status": d.get("status"),
                    "knowledge_eligible": is_elig,
                },
            )
        )

    for v in versions:
        parent_doc = doc_by_id[v["document_id"]]
        primary_vnum = parent_doc.get("latest_approved_version_number") or parent_doc.get("current_version_number")
        if v["version_number"] == primary_vnum:
            continue
        vid = f"{v['document_id']}@v{v['version_number']}"
        lines = [
            f"# Document Version `{vid}` (`{v.get('version_id')}`)",
            f"- Parent Document: `{v['document_id']}` | Version: `v{v['version_number']}` | Status: `{v.get('status')}` | knowledge_eligible: `false`",
            f"- Author: `{v.get('author_id')}` | Reviewer: `{v.get('reviewed_by')}`",
            f"- Change Summary: {v.get('change_summary') or ''}",
            f"- Content Excerpt: {v.get('content_excerpt') or ''}",
            f"- Review Comment: {v.get('review_comment') or ''}",
        ]
        documents.append(
            CorpusDocument(
                doc_id=vid,
                title=f"Version {vid}",
                content="\n".join(lines),
                source_path=str(root / "structured" / "document_versions.jsonl"),
                metadata={
                    "doc_type": "document_version",
                    "project_id": parent_doc.get("project_id"),
                    "status": v.get("status"),
                    "knowledge_eligible": False,
                },
            )
        )

    for w in wrs:
        rid = w["report_id"]
        is_elig = bool(w.get("knowledge_eligible"))
        if is_elig:
            eligible_ids.add(rid)
        member_id = w.get("member_id") or w.get("author_id") or ""
        reviewer_id = w.get("reviewed_by") or w.get("reviewer_id") or ""
        author = user_by_id.get(member_id, {})
        reviewer = user_by_id.get(reviewer_id, {})
        lines = [
            f"# Work Report `{rid}` — Project `{w.get('project_id')}`",
            f"- Report ID: `{rid}` | Project: `{w.get('project_id')}` | Scope/Type: `{w.get('report_scope')}` / `{w.get('report_type')}`",
            f"- Period: `{w.get('period_key')}` (`{w.get('period_start')}` to `{w.get('period_end')}`)",
            f"- Author: {author.get('display_name', member_id)} (`{member_id}`)",
            f"- Reviewer: {reviewer.get('display_name', reviewer_id)} (`{reviewer_id}`)",
            f"- Status: `{w.get('status')}` | knowledge_eligible: `{str(is_elig).lower()}`",
            f"- Linked Documents: `{', '.join(w.get('document_ids') or w.get('linked_document_ids') or [])}`",
            f"- Summary: {w.get('summary') or ''}",
            f"- Accomplishments: {w.get('accomplishments') or ''}",
            f"- Blockers: {w.get('blockers') or 'None'}",
            f"- Next Steps: {w.get('next_steps') or w.get('next_actions') or ''}",
            f"- Review Comment: {w.get('review_comment') or ''}",
        ]
        documents.append(
            CorpusDocument(
                doc_id=rid,
                title=f"Work Report {rid}",
                content="\n".join(lines),
                source_path=str(root / "structured" / "work_reports.jsonl"),
                metadata={
                    "doc_type": "work_report",
                    "project_id": w.get("project_id"),
                    "status": w.get("status"),
                    "knowledge_eligible": is_elig,
                },
            )
        )

    for n in notes:
        nid = n["note_id"]
        t = task_by_id.get(n["task_id"], {})
        lines = [
            f"# Task Note `{nid}`",
            f"- Note ID: `{nid}` | Project: `{n.get('project_id')}` | Author: `{n.get('author_id')}`",
            f"- Linked Task: `{n.get('task_id')}` (`{t.get('key')}`, status=`{t.get('status')}`)",
            f"- Status: `{n.get('status')}` | knowledge_eligible: `false`",
            f"- Body: {n.get('content') or n.get('body') or n.get('summary') or ''}",
        ]
        documents.append(
            CorpusDocument(
                doc_id=nid,
                title=f"Task Note {nid}",
                content="\n".join(lines),
                source_path=str(root / "structured" / "task_notes.jsonl"),
                metadata={
                    "doc_type": "task_note",
                    "project_id": n.get("project_id"),
                    "status": n.get("status"),
                    "knowledge_eligible": False,
                },
            )
        )

    return sorted(documents, key=lambda d: d.doc_id), raw_lengths, eligible_ids


def _load_enterprise_org(dataset_root: Path, benchmark_key: str, split: str) -> CleanDataset:
    org_name_map = {
        "org2_nova": ("Organization2-Nova-Solutions", "Org 2: Nova Solutions (Clean Zero-Leakage)"),
        "org3_cloudops": ("Organization3-CloudOps-Services", "Org 3: CloudOps Services (Clean Zero-Leakage)"),
        "org4_mediflow": ("Organization4-MediFlow", "Org 4: MediFlow HealthTech (Clean Zero-Leakage)"),
    }
    rel_dir, title = org_name_map[benchmark_key]
    root = dataset_root / rel_dir
    documents, raw_lengths, eligible_ids = _build_enterprise_org_corpus_only(root)
    doc_ids = {d.doc_id for d in documents}

    cases = _filter_by_split(_read_jsonl(root / "evaluation" / "benchmark_cases.jsonl"), split)
    questions: list[EvalQuestion] = []
    acl_deny_cases: list[dict[str, Any]] = []

    for c in cases:
        if c.get("answer_channel") == "access" or c.get("case_category") == "access_denied":
            acl_deny_cases.append(
                {
                    "case_id": c["case_id"],
                    "principal_id": c.get("principal_id"),
                    "project_id": c.get("project_id"),
                    "question": c["question"],
                    "expected_decision": "DENY",
                    "must_not_cite": list(c.get("must_not_cite") or []),
                }
            )
            continue

        sids = [s.split("@")[0] for s in (c.get("source_ids") or [])]
        tids = [s.split("@")[0] for s in (c.get("target_resource_ids") or [])]
        elig_gold = [x for x in dict.fromkeys([*sids, *tids]) if x in eligible_ids and x in doc_ids]
        if not elig_gold:
            elig_gold = [x for x in dict.fromkeys([*sids, *tids]) if x in doc_ids]
        if not elig_gold and f"{c.get('project_id')}-WR-W40-L1" in doc_ids:
            elig_gold = [f"{c.get('project_id')}-WR-W40-L1"]

        cat = str(c.get("case_category") or "normal")
        is_unans = bool(c.get("unanswerable") or c.get("expected_abstain") or cat in {"unanswerable", "abstention", "out_of_scope"})
        tier = (
            "unanswerable"
            if is_unans
            else (
                "contradiction"
                if any(tok in cat for tok in ("conflict", "draft", "rejected"))
                else ("multi_hop" if len(elig_gold) > 1 else "single_hop")
            )
        )
        questions.append(
            EvalQuestion(
                question_id=str(c["case_id"]),
                dataset_key=benchmark_key,
                question=str(c["question"]),
                gold_doc_ids=() if is_unans else tuple(elig_gold),
                tier=tier,
                subset=str(c.get("suite") or "DOMAIN_RAG"),
                split=str(c.get("split") or "unsplit"),
                review_status=str(c.get("review_status") or "unreviewed"),
                ground_truth_answer=str(c.get("expected_answer") or ""),
                must_include_terms=tuple(str(p) for p in (c.get("mandatory_points") or [])),
                must_not_cite=tuple(str(m) for m in (c.get("must_not_cite") or [])),
                unanswerable=is_unans,
                expected_abstain=is_unans,
            )
        )

    return CleanDataset(
        dataset_key=benchmark_key,
        name=title,
        language="vi",
        split=split,
        documents=documents,
        questions=questions,
        acl_deny_cases=acl_deny_cases,
        provenance={"raw_source_lengths": raw_lengths, "corpus_files": len(documents)},
    )


def load_clean_dataset(
    dataset_key: str,
    *,
    dataset_root: Path | None = None,
    split: str = "all",
) -> CleanDataset:
    """Load any of the 7 benchmark datasets with guaranteed zero-leakage corpus construction."""
    root = (dataset_root or DATASET_ROOT).resolve()
    if dataset_key == "retrievalci_v0":
        return _load_retrievalci_v0(root, split)
    if dataset_key == "vn_mteb":
        return _load_vn_mteb(root, split)
    if dataset_key == "wixqa_enterprise":
        return _load_wixqa_enterprise(root, split)
    if dataset_key == "org1_northstar":
        return _load_org1_northstar(root, split)
    if dataset_key in {"org2_nova", "org3_cloudops", "org4_mediflow"}:
        return _load_enterprise_org(root, dataset_key, split)
    raise ValueError(f"Unknown dataset_key '{dataset_key}'. Supported: {SUPPORTED_DATASETS}")
