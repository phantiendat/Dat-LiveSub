# VieNeu dùng chung cho macOS Apple Silicon

**Chỉ cài khi chủ máy đã duyệt vị trí / dung lượng.** Không chạy installer từ môi trường Codex/cloud, không đặt venv hoặc weights trong repo. Runtime mặc định: `~/Library/Application Support/DAT-AI/VieNeu`. Cache HF dùng `HF_HOME` hiện tại hoặc `~/.cache/huggingface` (đặt đúng cache đang dùng nếu có). Không tự ghi đè venv có phiên bản khác.

- VieNeu SDK **3.8.7**; model **v3 Turbo 48 kHz**, FP32 trên M1 Max. Không dùng v4 trả phí.
- Một server nạp model và làm nóng một lần, các ứng dụng khác dùng cùng endpoint. Xử lý inference tuần tự để tránh chạy model đồng thời.
- API chỉ nghe `127.0.0.1:18766`, không cần API key hoặc dịch vụ cloud. Không mở ra LAN.
- Cần Python 3.12 có sẵn. Có thể đặt `DAT_PYTHON` và `DAT_VIENEU_HOME` trước khi chạy. Nếu đổi đường dẫn/cổng, truyền các biến môi trường tương ứng khi chạy app từ Terminal. Không thay đổi runtime oMLX.

## Cài và chạy (trên Mac thật)

```bash
cd shared-vieneu
bash install.sh
ROOT="${DAT_VIENEU_HOME:-$HOME/Library/Application Support/DAT-AI/VieNeu}"
# Lần đầu duy nhất: cho phép tải model còn thiếu vào cache chung.
HF_HUB_OFFLINE=0 "$ROOT/run.sh"
# Các lần khác: "$ROOT/run.sh" (offline).
```

Giữ Terminal của server mở trong khi chạy các app; Ctrl-C dừng server. Chưa cấu hình LaunchAgent tự chạy, không thay đổi hệ thống. Nếu có model sẵn, thử offline ngay để tránh tải lại.

## Kiểm tra & tích hợp app khác

```bash
curl -fsS http://127.0.0.1:18766/health
curl -fsS http://127.0.0.1:18766/v1/audio/speech \
  -H 'Content-Type: application/json' \
  -d '{"model":"v3turbo","input":"Xin chào anh Đạt.","voice":"Thiện Minh","response_format":"pcm"}' \
  -o /tmp/dat-vieneu-test.pcm
# PCM signed 16-bit little-endian, mono, sample rate lấy từ X-Sample-Rate (48 kHz).
# Nếu đã có ffplay: ffplay -f s16le -ar 48000 -ac 1 /tmp/dat-vieneu-test.pcm
```

Endpoint tương tự OpenAI speech nhưng chỉ hỗ trợ `pcm`, tốc độ 1 (điều chỉnh khi phát), preset voice của VieNeu, header `X-Sample-Rate`. Đây không phải toàn bộ OpenAI Audio API. Model phát theo từng khối HTTP chunked; client đọc ngay, không chờ cả câu. Không log text. Dịch vụ loopback chỉ nên dùng cho ứng dụng tin cậy trên máy.

## Kiểm tra trước khi dùng

- `/health` trả `ready: true` sau warmup.
- Kiểm tra 3 câu ngắn/dài, giọng preset, streaming, offline, và hai client dùng chung.
- Đo từ lúc nhận câu đến khối PCM đầu (TTFA), độ trễ OCR/ASR → dịch → phát, CPU/GPU/RAM khi chạy cùng oMLX. Chưa có benchmark trên máy anh Đạt.
- Nếu lỗi, dừng server; không xoá cache/model dùng chung. Chuyển giọng Apple trong app khi cần.

## VoiceStudio (mở rộng tương thích ngược)

Bản service có `clone_wav` trong `/health` hỗ trợ thêm `POST /v1/audio/clone` nhận JSON gồm `input`, `reference_wav_base64` (WAV PCM mono 16-bit, tối đa 8 giây), `priority:"batch"`, trả PCM stream như endpoint cũ. Chỉ clone giọng đã có quyền. Dữ liệu tham chiếu nằm trong file tạm của request và được xóa khi hoàn tất. Không chấp nhận đường dẫn tùy ý từ client.

Client offline gửi `priority:"batch"` cho cả speech và clone. Các request live mặc định được ưu tiên giữa các lần suy luận; không ngắt câu đang chạy. Không nạp model thứ hai. Để nâng cấp, dừng server, sao lưu `service.py` hiện tại rồi chép file mới vào runtime hiện có; chạy `run.sh` offline lại. Không cài lại venv/weights. `/health` cần báo `clone_wav`.
