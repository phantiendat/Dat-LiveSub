# WhisperX dùng chung trên Mac Apple Silicon

- SDK chính thức **WhisperX 3.8.6 (stable)**; 3.8.7rc1 là prerelease, không dùng mặc định.
- **Whisper large-v3-turbo** đa ngôn ngữ, faster-whisper/CTranslate2 CPU INT8, 4 threads mặc định. Không tuyên bố GPU Metal/MPS hoặc thời gian xử lý thực tế khi chưa benchmark M1 Max. Turbo là lựa chọn tốc độ/chất lượng; không phải tên phiên bản WhisperX.
- Chỉ ASR realtime theo đoạn, không phải word-alignment hoặc diarization trực tiếp. Không cần token HF cho ASR/VAD mặc định (WhisperX đóng gói checkpoint VAD).
- Một server tại `127.0.0.1:18767`, một model thường trú; các app gọi HTTP. Không tự cài hoặc tải model từ Dat-LiveSub. Không mở LAN.
- Runtime ngoài repo: `~/Library/Application Support/DAT-AI/WhisperX`; dùng `HF_HOME` đã có, mặc định `~/.cache/huggingface`. Nếu WhisperX đã cài ở vị trí khác, cấu hình `DAT_WHISPERX_HOME` trỏ đúng runtime (venv/bin/python, phiên bản xác thực) trước khi chạy installer; không tự ghi đè phiên bản khác.
- Chỉ chạy installer khi chủ máy duyệt. Python 3.12 có sẵn; không thay đổi oMLX, VieNeu, Codex hoặc DeepSeek Harness. Guard 215GB free trước cài là dự phòng, phải kiểm tra còn >=200GB sau cài.

## Cài trên Mac thật

```bash
cd shared-whisperx
bash install.sh
ROOT="${DAT_WHISPERX_HOME:-$HOME/Library/Application Support/DAT-AI/WhisperX}"
# Nếu cache đã đủ, chạy offline ngay:
"$ROOT/run.sh"
# Nếu thiếu weights, dừng server rồi chỉ chạy online lần đầu sau khi được duyệt:
HF_HUB_OFFLINE=0 "$ROOT/run.sh"
```

Sau khi tải xong, chạy offline. Giữ terminal server mở. Không tự cấu hình LaunchAgent. Có thể thay số threads bằng DAT_WHISPERX_THREADS và port bằng DAT_WHISPERX_PORT (truyền cùng port khi mở app từ Terminal).

## API dùng chung

```bash
curl -fsS http://127.0.0.1:18767/health
# Nếu đã có ffmpeg, tạo PCM 16 kHz, mono, signed int16 little-endian (tối đa 30 giây/request)
ffmpeg -i sample.wav -t 30 -ac 1 -ar 16000 -f s16le /tmp/dat-whisperx-test.pcm
curl -fsS 'http://127.0.0.1:18767/v1/transcribe?language=en' \
  -H 'Content-Type: application/octet-stream' --data-binary @/tmp/dat-whisperx-test.pcm
```

Trả JSON `text`, `segments` (start/end tính từ đầu mỗi đoạn), `language`, `processing_ms`. Dùng `en`, `ja`, `zh`, `ko`, `vi` hoặc mã ISO hai chữ mà model hỗ trợ. HTTP 503 khi model bận; ứng dụng realtime có thể bỏ đoạn đã quá cũ. Không phải OpenAI Audio API toàn phần. Các app dài hơn 30 giây chia đoạn và cộng offset.

Ứng dụng offline cần word-level timestamps/diarization có thể gọi CLI `"$ROOT/venv/bin/whisperx"` với đúng model/cache khi **server đã dừng** để tránh nạp bản thứ hai vào RAM. Alignment mỗi ngôn ngữ hoặc diarization cần model phụ riêng, không tự tải trong chế độ live. Chạy CLI lâu cần ffmpeg có sẵn.

## Kiểm thử

`python3 -m unittest discover -s shared-whisperx -v` dùng ASR giả lập, không tải model. Trước merge/release: chạy thật trên M1 Max, đo ASR real-time factor, độ trễ VAD→ASR→Gemma→PCM đầu tiên, xử lý ổn định 30 phút, tiếng nói ngắn, nhạc nền, đổi ngôn ngữ, thu âm trong lúc TTS phát và kiểm tra dung lượng cache.

Mac: chọn Âm thanh → Bộ nhận dạng WhisperX (mặc định) → chọn ngôn ngữ → Bắt đầu. Apple Speech vẫn là phương án dự phòng chọn thủ công. OCR và phụ đề có sẵn không cần WhisperX.
