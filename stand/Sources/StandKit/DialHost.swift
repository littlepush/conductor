import Foundation

/// 把「监听地址」翻译成「拨号地址」。
///
/// stand.json 里的 host 是 podium 的监听地址：0.0.0.0（IPv4 通配）与 ::
/// （IPv6 通配）表示绑定全部网卡，它们不是可以访问的目标地址——URLSession
/// 对通配地址直接报 bad URL（实测），浏览器同样打不开。要访问本机上的
/// podium 时统一映射到回环地址：0.0.0.0 → 127.0.0.1，:: → ::1，其余原样。
///
/// 这套映射过去散落在 WebConsoleURL 与 AppState 里各自实现，HealthProber
/// 与 PodiumClient 漏掉了：host 配成 0.0.0.0 时健康探测每次都失败，supervisor
/// 把健康的 podium 误判为卡死并反复重启，Web UI 表现为间歇性连接失败。
/// 现在统一走这里，新增访问 podium 的调用点时也一律经过这个映射。
public enum DialHost {
    /// 监听地址 → 拨号地址（0.0.0.0 → 127.0.0.1，:: → ::1，其余原样返回）
    public static func dial(_ listeningHost: String) -> String {
        switch listeningHost {
        case "0.0.0.0":
            return "127.0.0.1"
        case "::":
            return "::1"
        default:
            return listeningHost
        }
    }
}
