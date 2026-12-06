import Foundation

/// An error the Tethered server sent back (FastAPI `{"detail": ...}`), or a transport failure.
struct APIError: LocalizedError, Equatable {
    let status: Int
    let message: String

    var errorDescription: String? { message }
    var isUnauthorized: Bool { status == 401 }
}

/// Talks to the Tethered (CareCircle) server's `/api/*` routes.
///
/// Auth is the same HttpOnly session cookie the website uses: URLSession keeps it in the
/// shared cookie store, so it survives relaunches until the server expires it (30 days).
final class APIClient: @unchecked Sendable {
    private(set) var baseURL: URL
    private let session: URLSession
    private let decoder: JSONDecoder
    private let encoder: JSONEncoder

    init(baseURL: URL) {
        self.baseURL = baseURL
        let config = URLSessionConfiguration.default
        config.httpCookieStorage = .shared
        config.httpCookieAcceptPolicy = .always
        config.httpShouldSetCookies = true
        config.timeoutIntervalForRequest = 20
        session = URLSession(configuration: config)
        decoder = Self.makeDecoder()
        encoder = Self.makeEncoder()
    }

    /// The server speaks snake_case; the app's models are camelCase.
    static func makeDecoder() -> JSONDecoder {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }

    static func makeEncoder() -> JSONEncoder {
        let e = JSONEncoder()
        e.keyEncodingStrategy = .convertToSnakeCase
        e.outputFormatting = .sortedKeys
        return e
    }

    func setBaseURL(_ url: URL) { baseURL = url }

    // MARK: verbs

    func get<T: Decodable>(_ path: String, query: [String: String] = [:]) async throws -> T {
        try await request("GET", path, query: query, body: Optional<Empty>.none)
    }

    func post<T: Decodable>(_ path: String) async throws -> T {
        try await request("POST", path, body: Optional<Empty>.none)
    }

    func post<T: Decodable, B: Encodable>(_ path: String, body: B) async throws -> T {
        try await request("POST", path, body: body)
    }

    func put<T: Decodable, B: Encodable>(_ path: String, body: B) async throws -> T {
        try await request("PUT", path, body: body)
    }

    func delete<T: Decodable>(_ path: String) async throws -> T {
        try await request("DELETE", path, body: Optional<Empty>.none)
    }

    // MARK: core

    private func request<T: Decodable, B: Encodable>(_ method: String, _ path: String,
                                                     query: [String: String] = [:], body: B?) async throws -> T {
        guard var comps = URLComponents(url: baseURL.appendingPathComponent(path), resolvingAgainstBaseURL: false) else {
            throw APIError(status: 0, message: "Bad server address.")
        }
        if !query.isEmpty {
            comps.queryItems = query.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) }
        }
        guard let url = comps.url else { throw APIError(status: 0, message: "Bad server address.") }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            req.httpBody = try encoder.encode(body)
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: req)
        } catch {
            throw APIError(status: 0, message: "Couldn't reach the Tethered server at \(baseURL.host() ?? baseURL.absoluteString).")
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else {
            throw APIError(status: status, message: Self.detail(from: data) ?? "Something went wrong (\(status)).")
        }
        if T.self == Empty.self { return Empty() as! T }
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            #if DEBUG
            print("Decode \(T.self) from \(path) failed: \(error)")
            #endif
            throw APIError(status: status, message: "The server sent something this app version doesn't understand.")
        }
    }

    /// FastAPI errors: `{"detail": "text"}` or, for validation, `{"detail": [{"msg": ...}]}`.
    static func detail(from data: Data) -> String? {
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        if let s = obj["detail"] as? String { return s }
        if let list = obj["detail"] as? [[String: Any]], let msg = list.first?["msg"] as? String {
            return msg.replacingOccurrences(of: "Value error, ", with: "")
        }
        return nil
    }
}

/// For routes whose response body we don't need.
struct Empty: Codable {}

/// Routes that answer `{"ok": true}`.
struct OK: Decodable { let ok: Bool? }
