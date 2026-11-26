import Foundation


public enum PortProbeResult: Equatable {

    case podium(version: String)

    case foreign

    case free
}


public struct HealthPayload: Decodable {
    public let status: String
    public let version: String
    public let `protocol`: Int?

    enum CodingKeys: String, CodingKey {
        case status, version, `protocol`
    }
}




public struct HealthProber {

    public var probe: (String, Int) -> PortProbeResult

    public init(probe: @escaping (String, Int) -> PortProbeResult = HealthProber.defaultProbe) {
        self.probe = probe
    }


    public static func healthURL(host: String, port: Int) -> URL? {
        var components = URLComponents()
        components.scheme = "http"

        let dialHost = DialHost.dial(host)

        components.host = dialHost.contains(":") ? "[\(dialHost)]" : dialHost
        components.port = port
        components.path = "/api/health"
        return components.url
    }


    public static func parseHealthPayload(_ data: Data) -> String? {
        guard let payload = try? JSONDecoder().decode(HealthPayload.self, from: data),
              payload.status == "ok", !payload.version.isEmpty, payload.protocol != nil else {
            return nil
        }
        return payload.version
    }




    public static func defaultProbe(_ host: String, _ port: Int) -> PortProbeResult {
        guard let url = healthURL(host: host, port: port) else { return .free }
        var request = URLRequest(url: url)
        request.timeoutInterval = 2

        let done = DispatchSemaphore(value: 0)
        var result = PortProbeResult.free
        URLSession.shared.dataTask(with: request) { data, response, _ in
            defer { done.signal() }
            if let data, response is HTTPURLResponse {
                result = parseHealthPayload(data).map { .podium(version: $0) } ?? .foreign
            } else {
                result = .free
            }
        }.resume()
        done.wait()
        return result
    }
}
