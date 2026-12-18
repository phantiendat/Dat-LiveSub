#!/bin/bash
# Đóng gói Dat-LiveSub thành file cài đặt dist/Dat-LiveSub-<phiên bản>.dmg
# (kéo app vào thư mục Applications như phần mềm bình thường).
set -euo pipefail
cd "$(dirname "$0")/.."

./build_app.sh
APP=build/Dat-LiveSub.app
VERSION=$(/usr/libexec/PlistBuddy -c "Print CFBundleShortVersionString" "$APP/Contents/Info.plist")
NAME="Dat-LiveSub"
OUT="dist/$NAME-$VERSION.dmg"

STAGE=build/dmg
rm -rf "$STAGE"; mkdir -p "$STAGE" dist
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
cat > "$STAGE/Đọc trước khi cài.txt" <<'TXT'
CÀI ĐẶT Dat-LiveSub
==================
1. Kéo Dat-LiveSub vào thư mục Applications.
2. Lần đầu mở: chuột phải vào Dat-LiveSub trong Applications, chọn "Mở", rồi bấm "Mở"
   (app chưa đăng ký chứng chỉ Apple nên macOS sẽ hỏi lại một lần).
   Nếu macOS vẫn chặn: Cài đặt hệ thống → Quyền riêng tư & Bảo mật → "Vẫn mở".
3. Cấp quyền khi app hỏi: Camera, Micro, Nhận dạng giọng nói, Ghi màn hình.

CẦN THÊM GÌ ĐỂ DÙNG ĐẦY ĐỦ
- Giọng Apple (Linh) và dịch qua API: dùng được ngay.
- Dịch local: dùng oMLX với Gemma 4 E4B 8-bit đã cài sẵn.
- VieNeu: chạy dịch vụ dùng chung bên ngoài app theo README. Piper và model tích hợp là tuỳ chọn.

CÓ GÌ MỚI Ở BẢN 3.0.0 (cùng tính năng với Dat-LiveSub 3.0 cho Windows)
- "Dịch và đọc trên: Máy này | Máy ngoài": có máy thứ hai trong nhà chạy TA-LiveSub Server thì để máy đó
  dịch và tạo giọng đọc. Mac chỉ quét chữ, hiện phụ đề và phát tiếng; giữa các câu không còn khoảng lặng.
  Mất kết nối thì app tự dịch tạm trên Mac (nếu đã cài model) và tự nối lại.
- Tuỳ chọn "Quét chữ (OCR): Máy này | Máy ngoài" (mặc định quét bằng Apple Vision trên Mac).
- Bộ dịch LM Studio: nút "Tìm máy" tự dò LM Studio trong mạng nhà.
- Cửa sổ "Giấy phép & ghi công". Logo mới "TA".
- Bỏ 3 giọng Piper không rõ giấy phép (Trầm Vang, Điềm Đạm, Alto Trầm); ai đang dùng tự chuyển sang Quang Huy.

Bản fork dùng bundle ID riêng, không thay thế TA-LiveSub gốc.

Yêu cầu: macOS 14 trở lên, máy Apple Silicon (M1 trở lên).
TXT

rm -f "$OUT"
hdiutil create -volname "$NAME" -srcfolder "$STAGE" -fs HFS+ -format UDZO -imagekey zlib-level=9 -ov "$OUT" >/dev/null
echo "✓ $PWD/$OUT ($(du -h "$OUT" | cut -f1))"
