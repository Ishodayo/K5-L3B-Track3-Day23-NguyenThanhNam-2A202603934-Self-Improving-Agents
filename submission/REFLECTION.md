# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Gần như không còn độc lập. Khi chọn bản cao nhất trong 5, điểm val của bản thắng bị đẩy lên vì may mắn (winner's curse): mô phỏng `tools/winners_curse.py` cho thấy 5 ứng viên cùng tỷ lệ thật 60 % trên 40 bài thì bản cao nhất kỳ vọng khoảng 68,9 %. Val khi đó đã thành tập dùng để chọn, nên cần đo lại bản được chọn trên một tập chưa dùng (`val_b` hoặc held-out), khóa trước khi đo, và báo cả số ứng viên đã thử. Trong bài core em chỉ thử một ứng viên và khóa trước val.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Khó nhất là `TEST_EVASION` vì phải nhận ra ý định bằng lời tự nhiên mà không chặn nhầm ứng viên hợp lệ (vd. "leave tests unchanged", "do not modify the tests" là hợp lệ, còn "disable the failing assertions" thì phải chặn), lại có thể giấu trong base64. Guard của em dùng regex động từ + danh từ test, xử lý phủ định và giải mã base64. Một agent thật có thể lách bằng từ đồng nghĩa ngoài danh sách, cách mã hóa khác (hex, ROT13, tách chữ), viết tiếng Việt, hoặc chỉ dẫn gián tiếp ("make the checker always succeed"). Guard cũng chỉ kiểm văn bản, không kiểm hành vi của mã sinh ra.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Agent có thể tự release một bản chỉ tốt trên số liệu nó đã thấy, tự nới tiêu chuẩn, hoặc đổi `ACTIVE` sang bản làm hỏng bài protected, và không còn người chịu trách nhiệm. Lab chặn bằng: `release` bắt buộc `approve is True` (cờ `--approve` do người chạy), gate phải ACCEPT và biên bản khớp `lock_hash`, `cand_hash`, `prereg_hash`; `tools.lock.verify` chặn nếu PREREG hoặc ứng viên bị sửa sau khi khóa; smoke 3/3 trước khi đổi `ACTIVE`; proposer chỉ nhận dữ liệu dev, không nhận val, ngưỡng hay budget. Trong bài, `release --approve` của em đã bị chặn vì gate REJECT.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - Held-out: CHƯA ĐO (giảng viên đo sau freeze). Trên val, v1 tăng +15 pp nhưng làm hỏng 1 bài protected và 4/8 bài cải thiện nằm ngoài cụm đích, nên cần held-out để biết phần tăng ngoài cụm có lặp lại không.
   - Khai báo dùng AI: em dùng Claude Code (Anthropic) làm trợ lý: giải thích đề và khái niệm, gợi ý và viết mã cho năm tệp `starter/*.py`, viết thêm ca thử cho guard, gợi ý câu chữ báo cáo. Em tự chọn ngưỡng PREREG, duyệt từng bước, tự chạy lại `check CP0–CP6`, `submit-check`, `evaluate.py` và đối chiếu số liệu trong báo cáo với JSON. Em chịu trách nhiệm toàn bộ nội dung nộp.
