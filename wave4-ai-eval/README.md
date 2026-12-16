# Continuum AI — Wave 4 Synthetic AI Evaluation Corpus & Harness (`wave4-ai-eval`)

> **Chủ sở hữu:** `ai-eval` (Agent 10b) · **Nhánh:** `research/Thang-wave4-ai-product-evaluation`
> **Khóa manifest:** `FROZEN_MANIFEST.json` (`continuum-w4-ai-eval-frozen-v1`)
> **Ngưỡng khóa trước khi chạy:** `WAVE4_AI_PRODUCT_EXPANSION/ai_evaluation/THRESHOLDS.md` (bản máy đọc: `eval/thresholds.json`)

## 1. Mục tiêu và nguyên tắc bất biến

1. **100% dữ liệu tổng hợp (`synthetic = true`)**, không chứa dữ liệu thật, không chứa mật khẩu/API key/token thật.
2. **Tách tuyệt đối seed và gold labels:** `seed/w4_seed_corpus.json` (`containsGoldAnswers = false`) chỉ chứa thực thể dự án phần mềm (2 tổ chức, 3 dự án, 11 vai trò, 16 tài liệu Tier-2 với nhiều phiên bản/trạng thái review/thu hồi/lỗi index, 3 Work Reports Tier-3 gồm 2 `APPROVED`/`INDEXED` + 1 `DRAFT`, 8 Task Notes Tier-4 luôn `knowledge_eligible=false` theo `DEC-W4-D04`, 13 Tasks với blockers/dependencies/activity xuyên biên thời gian, 1 Handover 2 revision + follow-up mở). Mọi câu hỏi, bằng chứng kỳ vọng và kết quả bắt buộc nằm riêng trong `eval/*.json`.
3. **Tách `dev` và `frozen test`:**
   - Tổng cộng **129 ca** (**38 `dev`** + **91 `frozen test`**, gồm **30 ca `smoke`** chọn từ tập `test` — 6 ca/tính năng).
   - Chỉ được điều chỉnh prompt/retrieval/rule trên `dev`. Tuyệt đối không tune trên `frozen test` và không hạ ngưỡng trong `thresholds.json`.
4. **Bảo toàn tuyệt đối dữ liệu Wave 3 & Wave 3.5:** không sửa bất kỳ tệp dataset/gold label/cổng tin cậy cũ nào (`test_benchmark_credibility_gates.py`).
5. **Tách biệt 5 lớp bằng chứng:** `DETERMINISTIC_FIXTURE`, `MOCK_PROVIDER`, `OFFLINE_REPLAY`, `LIVE_REAL_MODEL`, `HUMAN_EVALUATION` (`HUMAN_EVALUATION = NOT_EXECUTED`).

## 2. Cấu trúc thư mục

```text
wave4-ai-eval/
├── README.md
├── FROZEN_MANIFEST.json             # Checksum SHA-256 (CRLF->LF) + bảng đếm split
├── seed/
│   └── w4_seed_corpus.json          # Corpus seed thuần (không chứa gold/credentials)
├── eval/
│   ├── thresholds.json              # Bản JSON 1:1 của THRESHOLDS.md
│   ├── mutation_scenarios.json      # 9 kịch bản đột biến có kiểm soát trên isolated env
│   ├── g06_search_cases.json        # 12 dev + 30 test = 42 ca (kèm Tier-4 exclusion DEC-W4-D04)
│   ├── g12_task_assistant_cases.json# 8 dev + 17 test = 25 ca
│   ├── g09_gap_cases.json           # 6 dev + 16 test = 22 ca
│   ├── g13_capture_cases.json       # 7 dev + 16 test = 23 ca (Work Note + Periodic Report)
│   └── g10_handover_copilot_cases.json # 5 dev + 12 test = 17 ca
└── harness/
    ├── metrics.py                   # Bộ tính metric thuần Python + Wilson 95% CI + CostBudgetTracker
    ├── freeze_manifest.py           # Tạo & kiểm tra checksum FROZEN_MANIFEST.json
    ├── routes.default.json          # Ánh xạ route BE/SAG mặc định cho isolated env
    └── api_harness.py               # Harness gọi API thật của isolated env + guard chi phí/checkpoint
```

## 3. Quy trình nạp corpus vào môi trường tích hợp cô lập (phối hợp với `env`)

- Corpus trong `seed/w4_seed_corpus.json` phải được nạp qua **API/dịch vụ thật của `DATN_BE`** trên môi trường cô lập (không ghi tắt vào MongoDB/PostgreSQL/Qdrant để bỏ qua outbox/eligibility), sao cho luồng `review approve -> outbox -> SAG indexing`, `revoke`, `version supersede`, và trạng thái `FAILED` của `D10_REFUND_STATE_MACHINE@1` đều là trạng thái thực của hệ thống.
- Tài khoản ánh xạ theo `actorKey` chỉ lưu ngoài Git tại `.local/wave4-env/accounts.md` / JSON cục bộ; ID thật sau khi seed lưu tại `.local/wave4-env/eval_corpus_id_map.json`.

## 4. Lệnh kiểm thử

```powershell
$py = "F:\LEARN KÌ 8\ĐATN\.local\wave3-eval-venv\Scripts\python.exe"
& $py wave4-ai-eval\harness\freeze_manifest.py --verify
& $py -m pytest -q -p no:cacheprovider test_benchmark_credibility_gates.py tests\test_wave4_ai_eval_corpus_and_metrics.py
```
