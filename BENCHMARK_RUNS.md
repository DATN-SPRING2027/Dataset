# Chạy và lưu hai benchmark SAG theo project

> **⚠️ DEPRECATION & AUDIT NOTICE (Wave 3 / Wave 3.5 — `2026-12-14`):**
> Các bảng tổng hợp benchmark lịch sử trước Wave 3 (tháng 10–11/2026, bao gồm **Universe B `95.66%` Macro `Recall@5` / `0.9797` `MRR@5`** trong `Dataset/reports/seven-projects-benchmark-*` và các báo cáo Pre-Retrieve A/B cũ) **ĐÃ BỊ NGỪNG SỬ DỤNG CHO MỌI BÁO CÁO / POSTER / BÀI BÁO (`DEPRECATED`)** do kiểm toán Wave 3 (`WAVE3_AI_RESEARCH_VALIDATION/02_DATASET_AUDIT.md`, `FINAL_ACCEPTANCE_REPORT.md`) phát hiện:
> 1. **Rò rỉ nhãn vàng vào corpus (`53` corpus gold-leakage hits & cơ chế `D-01/D-02/D-03`):** `run_all_datasets_sag.py` cũ đã chèn nguyên văn câu hỏi/đáp án chuẩn/`mandatory_points` (`case_trace_by_lid`) vào toàn bộ `206/206` tài liệu doanh nghiệp, gộp multi-hop về 1 tài liệu và lọc post-hoc theo oracle.
> 2. **Tái sử dụng cache im lặng (`CACHED_REPLAY`):** `301/326` (`92.3%`) truy vấn trong phép so sánh Pre-Retrieve A/B dùng lại kết quả cũ thay vì chạy live (`SAG-BENCH-002`).
> 3. **Sai lệch metric & bất biến độ trễ:** Nghịch đảo `TTFT > E2E` (tới `4×` trên WixQA, vi phạm `SAG-BENCH-004`), lạm phát `Precision@K (Flex K)` (`+9.00 pp`), và `LLM Judge n_scored = 0`.
>
> **Chính sách bảo toàn lịch sử:** Toàn bộ nội dung và bản ghi cũ bên dưới cũng như các file JSON/MD trong `Dataset/reports/` **được giữ nguyên vẹn làm dấu vết kiểm toán (audit trail)** — tuyệt đối không xóa hoặc sửa số liệu lịch sử.
> **Nguồn chân lý hiện hành (100% LIVE, 0 gold leakage, 0 cache replay):** Xem `WAVE3_AI_RESEARCH_VALIDATION/` (`EXP-RET-FULL-LIVE-20261213`, `sag@103df40`: Core-7 Micro `Recall@5 = 81.27%`, Macro-7 `82.82%`, Policy D `84.06%`, Public-3 `99.02%`, Enterprise-4 `70.58%`, `100%` ACL ABR `44/44 + 11/11`) và bộ chạy hồi quy Wave 3.5 tại `WAVE35_SAG_HARDENING/experiments/run_wave35_benchmark.py`.

> **Cập nhật 2026-10-27:** Runner dùng API upload và schema `sag`; chỉ xác thực upload và xác nhận mapping scope được bypass cho benchmark. Một lượt smoke 8 file đã hoàn tất ingest, graph/tree và một câu hỏi; xem [kết quả](RetrievalCI_Bench_v0_2026/reports/20261027T132343Z-07ff89/smoke_result.json). Kết quả cũ không chứng minh protocol mới; xem [kiểm tra trước khi sửa](reports/e2e-realism-audit-20261027.md).

Hai entrypoint chính thức trong dataset dùng chung `sag_benchmark_runtime.py`:

- RetrievalCI: 81 tài liệu, 50 câu; giữ công thức chấm của `retrievalci`.
- VN-MTEB local: 130 tài liệu, 50 câu; báo cáo IR@5. Đây không phải full public leaderboard.

Cả hai khởi động **`sag_api.main.lifespan` thật**: EngineManager, hàng đợi ingestion, KnowledgeWorker, graph/tree và LLMClient của sản phẩm. Không có embedder/LLM/runtime mô phỏng, không tự publish graph/tree hoặc tự enrich E2.

Harness đăng nhập Continuum và kiểm tra scoped SAG session. Upload đi qua API HTTP thật; runner thay dependency xác thực chữ ký principal assertion riêng cho upload của project benchmark và ghi xác nhận Source/project mapping trực tiếp. Đây là hai bypass quyền/scope được chấp nhận, không phải kiểm thử E2E quyền Continuum. Queue và các bước nội bộ SAG chạy thật.

Câu hỏi đi qua **HTTP thật trên loopback `/api/v1/search/stream`**, gồm routing, ACL, truy xuất, sinh câu trả lời và citation validation. SAG cố định retrieval Top-K = 5. Timeout đọc từ frontend: 30 giây đến retrieval result, 45 giây idle sau result. Không preload embedding câu hỏi, không dùng gold labels chọn K hay retry; gold labels chỉ dùng sau khi nhận response để chấm.

Embedding/LLM dùng nguyên timeout và retry đang hiệu lực trong SAG sau startup overrides. E2 dùng policy của KnowledgeWorker; manifest lưu cấu hình thực tế và trạng thái bật/tắt E2. Ngân sách/ngưỡng hàng đợi giữ nguyên; việc bị hoãn không được tính thành enrich thành công. Harness chờ các job SAG hoàn tất và dừng khi có lỗi terminal; không cắt toàn bộ corpus ở mốc 3600 giây khi worker vẫn đang xử lý. Timeout/retry từng tác vụ vẫn do SAG quản lý.

`benchmark_support.py` quản lý owner, scope, hash fixture, checkpoint và kết quả bền trong DB. Các lượt chạy cũ được giữ nguyên để audit; protocol mới là **full SAG application**, khác retrieve-only fixed Top-5 của baseline RetrievalCI lịch sử. Không diễn giải bảng ghép thành so sánh ngang cùng protocol.

## Chạy mới

Từ thư mục gốc workspace (`<workspace-root>`, chứa `Dataset/` và `sag-laya-integration/`), dùng Python **3.12** (được khai báo tại `Dataset/pyproject.toml` và `.venv` của SAG API) và account **đã có, đang active** trong bảng `users`:

```powershell
$env:SAG_BENCHMARK_USER_ID = '<existing-SAG-user-id>'
$env:SAG_BENCHMARK_ORGANIZATION_ID = '<organization-id>'
$env:SAG_BENCHMARK_SCHEMA = 'sag'
$env:PYTHONUTF8 = '1'

# Bật LLM-as-Judge độc lập để chấm Answer Accuracy / Faithfulness tách biệt khỏi IR Recall@5:
$env:SAG_BENCHMARK_ENABLE_LLM_JUDGE = '1'

# (Tùy chọn) Chế độ Full-Stack HTTP+IAM qua DATN_BE thay vì loopback SAG service:
# $env:SAG_BENCHMARK_CONTINUUM_API_URL = 'http://127.0.0.1:3001'
# $env:SAG_BENCHMARK_CONTINUUM_TOKEN = '<bearer-token>'

& 'sag-laya-integration/SAG/apps/api/.venv/Scripts/python.exe' -u `
  'Dataset/RetrievalCI_Bench_v0_2026/scripts/run_bench_v0_sag.py' --enable-llm-judge

& 'sag-laya-integration/SAG/apps/api/.venv/Scripts/python.exe' -u `
  'Dataset/VN_MTEB_RAG_Bench_2026/scripts/run_vn_mteb_sag.py' --enable-llm-judge

# Chạy bộ 7 project trên tập holdout `test` (mặc định live 100%, cấm cache replay trừ khi truyền --allow-cache-replay):
& 'sag-laya-integration/SAG/apps/api/.venv/Scripts/python.exe' -u `
  'Dataset/run_seven_projects_full_pre_retrieve.py' all --split test --enable-llm-judge
```

### Quy tắc kiểm định độ tin cậy (Credibility Gates — cập nhật 2026-11-27)
- **Không replay cache im lặng (`SAG-BENCH-002`):** `run_seven_projects_full_pre_retrieve.py` mặc định chạy live 100% (`cached_reused_count == 0`, `measurement_mode="live"`). Cờ `--allow-cache-replay` chỉ dùng cho thử nghiệm cục bộ và gắn nhãn tường minh `measurement_mode="cached_replay"`.
- **Giữ nguyên cấu hình sản phẩm (`SAG-BENCH-003`):** `sag_benchmark_runtime.py` không còn tự ép `llm_max_tokens=512` hay monkey-patch `LLMClient._create_completion` mặc định; mọi override (nếu bật qua env) đều được ghi tường minh vào `manifest.execution`.
- **Tách biệt 4 trục đánh giá (`four_axis_scorecard`):** (1) **Retrieval Accuracy (IR)**, (2) **Answer Accuracy / Faithfulness** (yêu cầu `n_scored > 0` từ LLM Judge, không bao giờ đánh đồng Recall@5 với Answer Accuracy), (3) **Citation Accuracy** (loại trừ abstention và kiểm tra `must_not_cite`), và (4) **ACL Safety** (`acl_deny_cases_count > 0` trên cả 7 benchmark qua probe HTTP `/api/v1/search/stream` thật với token dự án/tổ chức trái phép).
- **Bất biến độ trễ (`SAG-BENCH-004`):** Mọi bản ghi và bảng phân vị `matched_answered` phải thỏa `0 <= retrieval_latency_ms <= first_token_ms <= latency_ms` trên cùng một tập mẫu khớp nhau.
- **Tách `dev` / `test` & minh bạch nguồn synthetic (`SAG-BENCH-001`):** Kiểm tra không trùng ID giữa `dev` và `test`; mọi ca synthetic chưa có 2 người duyệt giữ trung thực `review_status="unreviewed"`.

Mỗi bài benchmark sở hữu một `project_id` riêng cố định theo `(organization_id, benchmark_key)` (hoặc theo `SAG_BENCHMARK_PROJECT_ID` nếu chỉ định tường minh) và tạo `run_id` / `source_id` mới cho mỗi lần chạy. Trước khi nạp mới, runner **chỉ clean đúng dữ liệu của duy nhất `project_id` mà bài benchmark đó dùng** (các dòng PostgreSQL gắn với `project_id`, collection Qdrant `search_units_<project_id>` / `session_units_<project_id>`, và thư mục upload riêng của source đó) — **tuyệt đối không clean toàn bộ DB và không đụng tới bất kỳ project nào khác** trong PostgreSQL hay Qdrant.

Đây là các scope project của benchmark trong SAG. Runner không tạo entity Project/membership trong IAM của Continuum và không tự cấp quyền SSO. Muốn chọn project qua giao diện Continuum cần cấu hình Project/membership tương ứng ở IAM.

## Kết quả bền trong PostgreSQL

`benchmark_runs` được tạo trong schema ứng dụng, có khóa ngoại `user_id → users.id`. Mỗi bản ghi lưu scope, hash corpus/câu hỏi, model, thời gian, trạng thái, metric và toàn bộ kết quả từng câu trong JSONB. RetrievalCI lưu thêm diagnostics và các baseline lịch sử kèm báo cáo.

```sql
SELECT id, benchmark_key, user_id, project_id, source_id,
       status, started_at, finished_at,
       (manifest_json->>'documents')::int AS documents,
       (manifest_json->>'questions')::int AS questions
FROM sag.benchmark_runs
ORDER BY started_at DESC;

-- Kết quả SAG của RetrievalCI, loại baseline lịch sử khỏi tập câu chạy mới.
SELECT r.id, q->>'question_id', q
FROM sag.benchmark_runs r,
     LATERAL jsonb_array_elements(r.results_json->'rows') q
WHERE r.benchmark_key='retrievalci_v0' AND q->>'system'='sag_engine';

-- Kết quả từng câu VN-MTEB.
SELECT r.id, q->>'question_id', q
FROM sag.benchmark_runs r,
     LATERAL jsonb_array_elements(r.results_json->'questions') q
WHERE r.benchmark_key='vn_mteb';
```

Mỗi dataset cũng lưu file ở `reports/<run_id>/`, gồm `run_manifest.json` và các report của runner. `RUNNING` có checkpoint định kỳ; lỗi chuyển thành `FAILED`, giữ dữ liệu đã tạo để kiểm tra; hoàn tất chuyển thành `COMPLETED`.

## Diễn giải kết quả

- Mỗi lượt tạo project/source/collection mới và ingest lại tài liệu. Không tự bỏ qua E2/synthesis khác cấu hình sản phẩm.
- Đọc `execution` và `pipeline` trong manifest để biết policy, trạng thái E2 và tác vụ thành công/thất bại/hoãn của đúng lượt chạy.
- `COMPLETED` nghĩa là đã chạy hết câu hỏi; xem thêm số `execution_errors`. Response retrieval đã nhận nhưng generation timeout được giữ cùng mã lỗi, không biến thành câu trả lời thành công.
- So sánh quốc tế lưu trước đây là tham chiếu lịch sử, không phải provider vừa được gọi lại và không đảm bảo cùng corpus/protocol với lượt này. Runner VN mới không in số leaderboard hardcode.
- Các citation lấy từ response SAG thật. Judge độc lập chấm faithfulness/relevance theo protocol bên dưới; đây không phải human accuracy. Chi phí không đo được để `null`; token count bắt buộc bởi schema RetrievalCI dùng 0 kèm metadata `token_usage_measured=false`, không phải mức tiêu thụ thực tế.
- Thời gian truy xuất tính từ HTTP search đến sự kiện `result`; thời gian Q&A đến `completed` hoặc lỗi. Không bao gồm ingest, không preload/cache trước câu hỏi; runtime có thể tự cache theo hành vi sản phẩm.

## Protocol chất lượng và latency

`run_sag_benchmarks.ps1` chạy hai dataset tuần tự rồi xác minh DB và scope. Không hỗ trợ tiếp tục corpus ingest dở.

- Chất lượng truy xuất dùng metric dataset: recall/precision/MRR/MAP/nDCG; precision@K chia đúng K. VN được báo cáo riêng Legal và Hotpot.
- Chất lượng trả lời dùng rubric faithfulness/relevance 1–5 của RetrievalCI, judge `deepseek-ai/DeepSeek-V3.2`, khác generator SAG. Prompt, lỗi chấm và rationale được giữ; không thay output lỗi bằng điểm mặc định. VN chỉ có qrels, không có reference answer: faithfulness dựa trên evidence, không gọi là answer accuracy/EM/F1.
- Ba lượt query tuần tự: first pass không chủ động preload embedding; hai lượt warm với thứ tự xoay cố định. Không chọn lượt nhanh nhất/điểm tốt nhất. Báo cáo p50/p95 nearest-rank, retrieval, token đầu tiên, Q&A và lỗi; phân phối thành công tách khỏi tất cả attempts. Không cam kết physical cold cache.
- Judge chạy ngoài đồng hồ request. Các lời gọi judge không tính vào latency SAG.
- `first_token_ms` là thời gian đến `summary.delta` công khai đầu tiên. SAG giữ private delta của provider đến khi kiểm chứng citation, nên đây là thời gian đến câu trả lời đã kiểm chứng, không phải raw model TTFT. Không so con số này với TTFT token thô của provider.
- `execution.query_replays=0` ở manifest cũ chỉ việc không tự retry query lỗi trong một lượt. Hai warm replay độc lập được lưu đủ trong `quality_latency.protocol.latency_repetitions=3`; lỗi không bị chọn bỏ.
- Track Top-5 của RetrievalCI dùng kết quả retrieval từ lượt Q&A thật. Hosted baseline lưu sẵn là lịch sử; latency không phải phép so tốc độ nhân quả.
- `international_references.json` lưu các mô hình đã nhắc trong dataset và nguồn kiểm chứng. Không có credential để chạy mới OpenAI/AWS/Azure/Vertex; không dùng mock làm số liệu chất lượng thật. Bảng VN full leaderboard không đủ thông tin để đối chiếu latency và khác corpus local.
- `quality_latency.json` giữ điểm từng câu, rationale, mọi lần đo và các aggregate. Bản hoàn tất được ghi vào manifest JSONB của `benchmark_runs`; VN còn ghi trực tiếp trong report JSON.

Luồng ingest mặc định không gọi LLM Event/Entity theo chunk và **đã loại bỏ hoàn toàn bước E2 LLM Enrichment** khỏi Phase 5 sau phép đo đối chứng A/B trên toàn bộ 81 file / 50 câu hỏi của RetrievalCI (`20261029T031043Z-bb191f` không E2 đạt **Score `93.64`**, `Recall 99.17%`, `Precision 80.73%`, `Abstention 100%`, phí ingest **`$0.003755`** so với `20261029T103921Z-183d1c` bật Full 258 E2 jobs chỉ đạt **Score `93.42`**, `Recall 99.17%`, `Precision 80.00%`, `Abstention 80%`, đốt thêm `151,435` LLM tokens = **`$0.012841`**, gấp `3.42x` phí ingest mà không tìm thêm được bất kỳ tài liệu Ground Truth nào). Phase 5 chỉ chạy `FOUNDATION` (`E0/E1` tất định + `DenseGraph` tái sử dụng 100% cache embedding từ Phase 2C + cây định tuyến `Leiden`). Xem chi tiết bằng chứng tại `../sag-laya-integration/SAG/docs/adr-remove-e2-llm-enrichment.md`.

## Launcher tương thích

`run_isolated_benchmark.py retrievalci|vn_mteb` gọi script tương ứng với schema `sag` chuẩn. Tên file được giữ để tương thích; launcher không tạo schema riêng.

`summarize_benchmark_runs.py <ci-run-id> <vn-run-id>` tìm registry trong `sag`
và các schema benchmark, xác minh file = DB và kiểm tra scope bằng đúng schema
của từng run. Những scope này chưa tự xuất hiện trong backend đang cấu hình
`search_path=sag`; muốn xem chúng qua API/UI cần trỏ backend kiểm tra sang schema
tương ứng và cấu hình quyền Continuum phù hợp.

Query HTTP chạy ở process riêng với API, để event-loop stall không làm sai đồng
hồ timeout của client. Manifest lưu PID client, hash toàn bộ mã API và cấu hình
logging. Lượt chẩn đoán INFO ngày 27/10 được lưu riêng; lượt hiện tại dùng mức
DEBUG được cấu hình trong SAG. Riêng log DEBUG nội dung SSE bị tắt để tránh ghi
toàn văn bằng chứng vào log. Không đổi cấu hình mô hình, E2, retry hoặc timeout
để cải thiện điểm.
