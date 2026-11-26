import Foundation


///




///




public enum DialHost {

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
