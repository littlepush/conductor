import Foundation

/// The unified REST request module shared by every screen (design §5
/// `PodiumClient`). Builds podium URLs from the normalized base, attaches
/// the shared authentication header, applies the per-request time limit and
/// translates failures into the explained `PodiumAPIError` cases.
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
    /// The base never carries a path, so replacing the path component is
    /// always the correct join.
    func url(for path: String) -> URL? {
        guard var components = URLComponents(url: baseURL, resolvingAgainstBaseURL: false) else {
            return nil
        }
        components.path = path
        components.query = nil
        components.fragment = nil
        return components.url
    }

    /// Performs `GET path` and decodes the JSON response body.
    func get<Response: Decodable>(_ path: String) async throws -> Response {
        guard let url = url(for: path) else {
            throw PodiumAPIError.invalidAddress("The server address is not usable.")
        }
        var request = URLRequest(url: url)
        request.timeoutInterval = timeout
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let header = auth.authorizationHeader {
            request.setValue(header, forHTTPHeaderField: "Authorization")
        }

        let data: Data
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
            do {
                return try JSONDecoder().decode(Response.self, from: data)
            } catch {
                throw PodiumAPIError.decoding(error.localizedDescription)
            }
        case 401:
            throw PodiumAPIError.unauthorized
        default:
            if let body = try? JSONDecoder().decode(PodiumErrorBody.self, from: data) {
                throw PodiumAPIError.api(code: body.error.code, message: body.error.message)
            }
            throw PodiumAPIError.transport("The server answered with HTTP \(http.statusCode).")
        }
    }
}
