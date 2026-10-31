import Foundation

/// 端口探测的结果分类
public enum PortProbeResult: Equatable {
    /// 端口上有 podium 在应答，附带版本号
    case podium(version: String)
    /// 端口上有进程应答，但不是 podium
    case foreign
    /// 端口空闲（连接被拒绝，或其他网络错误按空闲处理）
    case free
}

/// GET /api/health 的应答内容（api.md §3：永不鉴权，返回 version / protocol / baton_version）
public struct HealthPayload: Decodable {
    public let status: String
    public let version: String
    public let `protocol`: Int?

    enum CodingKeys: String, CodingKey {
        case status, version, `protocol`
    }
}

/// 端口身份判定：区分「自己的 podium」「外来进程」「端口空闲」。
/// 判定原则与 installer/install.sh 一致：应答里有 status/version/protocol 就是 podium，
/// 绝不干扰外来进程。
public struct HealthProber {
    /// 探测一次的实现，测试时注入假实现，避免真实网络
    public var probe: (String, Int) -> PortProbeResult

    public init(probe: @escaping (String, Int) -> PortProbeResult = HealthProber.defaultProbe) {
        self.probe = probe
    }

    /// 构造健康检查的 URL
    public static func healthURL(host: String, port: Int) -> URL? {
        var components = URLComponents()
        components.scheme = "http"
        // 通配监听地址（0.0.0.0 / ::）不能直接访问，映射到回环地址再拨号
        let dialHost = DialHost.dial(host)
        // IPv6 地址在 URL 里要加方括号
        components.host = dialHost.contains(":") ? "[\(dialHost)]" : dialHost
        components.port = port
        components.path = "/api/health"
        return components.url
    }

    /// 解析 health 应答：是 podium 的应答就返回版本号，否则返回 nil
    public static func parseHealthPayload(_ data: Data) -> String? {
        guard let payload = try? JSONDecoder().decode(HealthPayload.self, from: data),
              payload.status == "ok", !payload.version.isEmpty, payload.protocol != nil else {
            return nil
        }
        return payload.version
    }

    /// 用 URLSession 探测一次（同步等待结果，调用方在后台线程使用）。
    /// 连接被拒绝按端口空闲处理；其他网络错误也按空闲处理——真正拉起失败会走崩溃重启路径，
    /// 由健康轮询继续兜底。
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
