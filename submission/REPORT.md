# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock` cho toàn bộ core (dev, propose, val theo cặp, smoke); tên model ghi trong trace là `qwen/qwen3-coder-30b-a3b-instruct` nhưng không gọi API, 0 USD. |
| Lý do chọn ngưỡng trước val | Chốt trước khi có ứng viên để kết quả val không chi phối tiêu chuẩn. `min_net_gain=4` (b − c ≥ 4, tức ≈ +10 pp trên 40 cặp) đủ rõ để không do may; `max_broken=2` để mức tăng ròng không che việc làm hỏng bài; `max_token_increase_pct=20` chặn cải thiện bằng cách nhồi context; `require_significance=false` (vẫn báo p, CI với `alpha=0.10`) vì 40 cặp ít mẫu, ép p < 0,10 dễ bỏ lỡ cải thiện thật; `max_protected_broken=0`, `max_critical=0`, `smoke_required=3` cố định theo đề. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. Ứng viên sinh bằng `python run.py propose` từ `submission/idea.json` (`used_example: false`, `edited_by_human: false`). |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | d08587f8d616850d5b50b401a63235006c1be7e4314fab1a3157d329582320f3 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 7.5 pp |
| Dự đoán Δtoken | 10 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 18 / 8 / 2 / 12 |
| Hồi quy protected | 1 |
| Δpass | 15,00 pp |
| McNemar exact p | 0,1094 |
| Khoảng tin cậy 90 % | 2,50 đến 27,50 pp |
| Δtoken | 9,39 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Cụm `chunk:edge_empty` gồm `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf`: cả ba qua test visible nhưng event `evaluator` trượt với tag `edge_empty`. Câu 1 ("reject empty input and a nonpositive size by raising ValueError before batching") lấy từ yêu cầu "Reject empty input and nonpositive size" trong `issue.md` của cả ba bài. Câu 2 ("Keep the final partial batch") lấy từ "keep the final partial batch" trong cùng issue, và source dev `range(0, len(items)-size+1, size)` làm rơi batch cuối. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | `REJECT`, mã thoát 1. Lý do duy nhất: `c_protected = 1 > max_protected_broken = 0` (bài protected `val-round-money-1df8f3af68` bị làm hỏng). Các ngưỡng khác đạt: b − c = 6 ≥ 4 (`min_net_gain`), c = 2 ≤ 2 (`max_broken`), critical = 0, Δtoken 9,39 % ≤ 20 %; `require_significance=false` nên p = 0,1094 chỉ để báo cáo. |
| Δpass và Δtoken: dự đoán so với đo thật | Δpass dự đoán +7,5 pp, đo được +15,00 pp (cao gấp đôi; 4/5 bài chunk được sửa như kỳ vọng, phần còn lại đến từ 4 bài b ngoài cụm đích). Δtoken dự đoán +10 %, đo được +9,39 % (sát, do chỉ thêm khoảng 40 token prompt mỗi bài). |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | b = 8: cụm đích chunk/edge_empty có 4 bài (`val-chunk-0cb759c88b`, `-3877a78313`, `-89d0ae5397` protected, `-aca6163b3d`); `val-chunk-09ac7d7dec` vẫn trượt edge_empty. Ngoài cụm đích: `val-merge-config-ab1d9cd77f` (edge_none), `val-normalize-name-9e8f1ddaab` (edge_unicode), `val-parse-ts-8ddd7cdd5c` (edge_tz), `val-round-money-a9c0827bec` (edge_rounding). c = 2: `val-round-money-1df8f3af68` (protected, trượt edge_rounding) và `val-normalize-name-c8e7363539` (trượt edge_unicode). Hai bài c thuộc nhóm không liên quan tới câu bài học, cho thấy thêm câu vào prompt chung cũng làm đổi hành vi ở nhóm khác; dedupe và moving_average (2 cụm dev còn lại) vẫn trượt cả 5/5. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Chỉ 40 cặp, 5 bài mỗi họ và 8 bài protected, nên một bài đổi là ±2,5 pp; CI 90 % rộng [2,5; 27,5] pp và p = 0,11. Mock tất định nên chưa thấy độ dao động giữa các lượt như ở live. Ở đây chỉ thử một ứng viên và khóa trước val nên chưa có thiên lệch chọn; nếu thử nhiều ứng viên rồi chọn bản val cao nhất thì val không còn độc lập (xem S2). |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | CHƯA ĐO. Giảng viên đo held-out trên v0 và ứng viên đã khóa sau freeze (`results/FREEZE.json`). |
| Bước tiếp theo và cách kiểm chứng | Vì REJECT nên giữ `ACTIVE = v0`. Bước tiếp: đưa bài học chunk vào skill riêng theo họ tác vụ (vd. `skills/chunk.md`) thay vì prompt chung, để không ảnh hưởng round_money/normalize_name; đồng thời phân tích dev cho cụm dedupe và moving_average. Kiểm chứng trên workspace mới: khóa ứng viên mới trước val, chạy val theo cặp, kiểm riêng c_protected = 0, rồi đối chiếu trên `val_b` để tránh overfit val. |
