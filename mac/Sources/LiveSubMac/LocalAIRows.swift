#if canImport(LiveSubCore)
import LiveSubCore
#endif
import Foundation
import SwiftUI

struct OMLXRows: View {
    @EnvironmentObject var settings: AppSettings
    @State private var models: [String] = []
    @State private var status = ""
    @State private var loading = false

    var body: some View {
        TextField("Địa chỉ oMLX", text: $settings.localBaseURL)
        TextField("Model ID", text: $settings.localModel)
        if !models.isEmpty {
            Picker("Model trên oMLX", selection: $settings.localModel) {
                if !models.contains(settings.localModel) {
                    Text("Chọn model").tag(settings.localModel)
                }
                ForEach(models, id: \.self) { Text($0).tag($0) }
            }
        }
        Button(loading ? "Đang kiểm tra…" : "Lấy danh sách model") {
            Task { await loadModels() }
        }.disabled(loading)
        Text(status.isEmpty ? "Chọn đúng Gemma 4 E4B 8-bit đã cài trên oMLX; app không tải weights." : status)
            .font(.caption).foregroundStyle(.secondary)
    }

    @MainActor private func loadModels() async {
        loading = true
        defer { loading = false }
        let base = settings.localBaseURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let url = URL(string: base.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/models"),
              url.scheme == "http" || url.scheme == "https" else {
            status = "Địa chỉ oMLX không hợp lệ (cần /v1)."
            return
        }
        do {
            var request = URLRequest(url: url, timeoutInterval: 5)
            if let key = LocalOMLXAuth.key(for: base) { request.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization") }
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else {
                status = "oMLX chưa sẵn sàng hoặc cần cấu hình lại server."
                return
            }
            struct ModelList: Decodable {
                struct Entry: Decodable { let id: String }
                let data: [Entry]
            }
            let ids = try JSONDecoder().decode(ModelList.self, from: data).data.map(\.id)
            guard settings.localBaseURL.trimmingCharacters(in: .whitespacesAndNewlines) == base else { return }
            models = ids
            status = ids.isEmpty ? "Không tìm thấy model; hãy kiểm tra oMLX." : "Chọn Gemma 4 E4B 8-bit trong danh sách."
        } catch {
            status = "Không kết nối được oMLX: \(error.localizedDescription)"
        }
    }
}

struct SharedVoiceStatus: View {
    @EnvironmentObject var controller: AppController
    @State private var status = "VieNeu: chưa kiểm tra dịch vụ."
    var body: some View {
        HStack {
            Text(status).font(.caption).foregroundStyle(.secondary)
            Button("Kiểm tra") {
                Task {
                    if await SharedVieneu.healthy(), controller.vieneuVoice.isAvailable {
                        controller.applySpeech()
                        status = "VieNeu dùng chung: sẵn sàng."
                    } else {
                        status = "Chưa sẵn sàng; kiểm tra runtime và dịch vụ cổng \(SharedVieneu.port)."
                    }
                }
            }.controlSize(.small)
        }
    }
}
