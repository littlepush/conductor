import Foundation

/// The single implementation of the request-path join rule: every REST and
/// WebSocket request appends its endpoint path onto the base URL's path, so
/// a base address that carries a prefix — a conductor service base like
/// `https://host/p/{service_id}` (design §8) — keeps that prefix on every
/// API and WebSocket call. Origin-only bases behave exactly as before.
enum PodiumURLJoin {
    /// Appends an endpoint path (`/api/…`, `/ws/…`) to the base path.
    /// A root-only base path (`""` or `"/"`) leaves the endpoint unchanged.
    static func joinedPath(basePath: String, path: String) -> String {
        var base = basePath
        while base.hasSuffix("/") { base.removeLast() }
        guard !base.isEmpty else { return path.hasPrefix("/") ? path : "/" + path }
        return base + (path.hasPrefix("/") ? path : "/" + path)
    }

    /// Builds the request path for one base URL string and endpoint path.
    static func joinedPath(baseURL: URL, path: String) -> String {
        joinedPath(basePath: baseURL.path, path: path)
    }
}

/// The unified REST request module shared by every screen (design §5
/// `PodiumClient`). Builds podium URLs from the normalized base, attaches
/// the shared authentication header, applies the per-request time limit and
/// translates failures into the explained `PodiumAPIError` cases. The base
/// may carry a relay path prefix (the reserved `kind=conductor`
/// `/p/{service_id}` form); every request path is appended after it, never
/// replacing it (design §3).
struct PodiumClient: Sendable {
    let baseURL: URL
    let auth: PodiumCredential
    /// Per-request time limit in seconds (design: 5 s per test step).
    var timeout: TimeInterval = 5
    /// Injectable so tests can route requests through a mock protocol.
    var session: URLSession = .shared

    init(baseURL: URL, auth: PodiumCredential, timeout: TimeInterval = 5, session: URLSession = .shared) {
        self.baseURL = baseURL
        self.auth = auth
        self.timeout = timeout
        self.session = session
    }

    /// Builds the absolute URL for an API path such as `/api/health`.
    /// The endpoint path is appended to the base URL's own path (see
    /// `PodiumURLJoin`), so a conductor service base `…/p/{id}` keeps its
    /// prefix. Query values are percent-encoded (needed for `?q=` search
    /// and filesystem paths).
    func url(for path: String, query: [String: String] = [:]) -> URL? {
        guard var components = URLComponents(url: baseURL, resolvingAgainstBaseURL: false) else {
            return nil
        }
        components.path = PodiumURLJoin.joinedPath(baseURL: baseURL, path: path)
        components.fragment = nil
        if !query.isEmpty {
            components.queryItems = query
                .sorted { $0.key < $1.key }
                .map { URLQueryItem(name: $0.key, value: $0.value) }
        } else {
            components.query = nil
        }
        return components.url
    }

    /// Builds a GET request with the shared authentication header. The file
    /// download (§13.8) uses it to stream the response with progress while
    /// staying on the same request-building rules as every other call.
    func authorizedGetRequest(path: String, query: [String: String] = [:], timeout: TimeInterval = 120) -> URLRequest? {
        guard let url = url(for: path, query: query) else { return nil }
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = timeout
        if let header = auth.authorizationHeader {
            request.setValue(header, forHTTPHeaderField: "Authorization")
        }
        return request
    }

    /// Performs one JSON request and decodes the response body. Empty 204
    /// bodies are surfaced as nil data for the no-content callers.
    private func perform(
        method: String,
        path: String,
        query: [String: String],
        body: Data?,
        contentType: String
    ) async throws -> (data: Data?, status: Int) {
        guard let url = url(for: path, query: query) else {
            throw PodiumAPIError.invalidAddress("The server address is not usable.")
        }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = timeout
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            request.httpBody = body
            request.setValue(contentType, forHTTPHeaderField: "Content-Type")
        }
        if let header = auth.authorizationHeader {
            request.setValue(header, forHTTPHeaderField: "Authorization")
        }

        let data: Data?
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw PodiumAPIError.map(error)
        }
        guard let http = response as? HTTPURLResponse else {
            throw PodiumAPIError.transport("The response carried no HTTP status.")
        }

        switch http.statusCode {
        case 200...299:
            return (data, http.statusCode)
        case 401:
            throw PodiumAPIError.unauthorized
        default:
            if let body = data, let decoded = try? JSONDecoder().decode(PodiumErrorBody.self, from: body) {
                throw PodiumAPIError.api(code: decoded.error.code, message: decoded.error.message, details: decoded.details)
            }
            throw PodiumAPIError.transport("The server answered with HTTP \(http.statusCode).")
        }
    }

    private static let jsonEncoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        return encoder
    }()

    private func jsonBody<B: Encodable>(_ body: B) throws -> Data {
        do {
            return try Self.jsonEncoder.encode(body)
        } catch {
            throw PodiumAPIError.transport("The request body could not be built: \(error.localizedDescription)")
        }
    }

    private func decodeResponse<Response: Decodable>(_ data: Data?) throws -> Response {
        guard let data, !data.isEmpty else {
            throw PodiumAPIError.decoding("The server answered with an empty body.")
        }
        do {
            return try JSONDecoder().decode(Response.self, from: data)
        } catch {
            throw PodiumAPIError.decoding(error.localizedDescription)
        }
    }

    /// Performs `GET path?query` and decodes the JSON response body.
    func get<Response: Decodable>(_ path: String, query: [String: String] = [:]) async throws -> Response {
        let (data, _) = try await perform(method: "GET", path: path, query: query, body: nil, contentType: "application/json")
        return try decodeResponse(data)
    }

    /// Performs `POST path` with a JSON body and decodes the response.
    func post<Body: Encodable, Response: Decodable>(
        _ path: String,
        query: [String: String] = [:],
        body: Body
    ) async throws -> Response {
        let (data, _) = try await perform(
            method: "POST", path: path, query: query,
            body: try jsonBody(body), contentType: "application/json"
        )
        return try decodeResponse(data)
    }

    /// Performs `PATCH path` with a JSON body and decodes the response.
    func patch<Body: Encodable, Response: Decodable>(
        _ path: String,
        body: Body
    ) async throws -> Response {
        let (data, _) = try await perform(
            method: "PATCH", path: path, query: [:],
            body: try jsonBody(body), contentType: "application/json"
        )
        return try decodeResponse(data)
    }

    /// Performs `PUT path` with a JSON body and decodes the response.
    func put<Body: Encodable, Response: Decodable>(
        _ path: String,
        body: Body
    ) async throws -> Response {
        let (data, _) = try await perform(
            method: "PUT", path: path, query: [:],
            body: try jsonBody(body), contentType: "application/json"
        )
        return try decodeResponse(data)
    }

    /// Performs `DELETE path`, expecting 204 without a body.
    func delete(_ path: String) async throws {
        _ = try await perform(method: "DELETE", path: path, query: [:], body: nil, contentType: "application/json")
    }

    /// Performs `POST path` with an already-built body (multipart uploads)
    /// and decodes the JSON response.
    func postRaw<Response: Decodable>(_ path: String, body: Data, contentType: String) async throws -> Response {
        let (data, _) = try await perform(method: "POST", path: path, query: [:], body: body, contentType: contentType)
        return try decodeResponse(data)
    }

    /// Performs `GET path?query` and returns the raw bytes (attachments and
    /// downloads read original file data; credentials never enter the URL).
    func getRawData(_ path: String, query: [String: String] = [:]) async throws -> Data {
        let (data, _) = try await perform(method: "GET", path: path, query: query, body: nil, contentType: "application/json")
        guard let data else {
            throw PodiumAPIError.decoding("The server answered with an empty body.")
        }
        return data
    }
}
