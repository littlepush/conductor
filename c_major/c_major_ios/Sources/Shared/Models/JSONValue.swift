import Foundation

/// A decoded JSON value of unknown shape. Podium carries several open-ended
/// payloads (event `data`, tool-call `targets` / `content` / `raw`, prompt
/// blocks) whose exact fields belong to the producer; this enum keeps them
/// decodable without hard-coding every field, and comparable so the reducer
/// can skip no-op updates.
enum JSONValue: Codable, Equatable, Sendable {
    case null
    case bool(Bool)
    case number(Double)
    case string(String)
    case array([JSONValue])
    case object([String: JSONValue])

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let value = try? container.decode(Bool.self) {
            self = .bool(value)
        } else if let value = try? container.decode(Double.self) {
            self = .number(value)
        } else if let value = try? container.decode(String.self) {
            self = .string(value)
        } else if let value = try? container.decode([JSONValue].self) {
            self = .array(value)
        } else if let value = try? container.decode([String: JSONValue].self) {
            self = .object(value)
        } else {
            throw DecodingError.dataCorruptedError(
                in: container,
                debugDescription: "The value is not a supported JSON kind."
            )
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .null: try container.encodeNil()
        case .bool(let value): try container.encode(value)
        case .number(let value): try container.encode(value)
        case .string(let value): try container.encode(value)
        case .array(let value): try container.encode(value)
        case .object(let value): try container.encode(value)
        }
    }

    // Typed readers. Numbers arrive as Double regardless of the wire kind,
    // so integer readers round; a missing or differently-typed key is nil.
    var stringValue: String? {
        if case .string(let value) = self { return value }
        return nil
    }

    var intValue: Int? {
        if case .number(let value) = self, value.rounded() == value {
            return Int(value)
        }
        return nil
    }

    var doubleValue: Double? {
        if case .number(let value) = self { return value }
        return nil
    }

    var arrayValue: [JSONValue]? {
        if case .array(let value) = self { return value }
        return nil
    }

    var objectValue: [String: JSONValue]? {
        if case .object(let value) = self { return value }
        return nil
    }

    /// String content of a text block such as `{type: "text", text: "…"}`.
    /// The nested `{type: "content", content: {…}}` wrapping that producers
    /// use for tool output is unwrapped as well.
    var textBlockContent: String? {
        guard case .object(let object) = self else { return nil }
        if let text = object["text"]?.stringValue {
            return text
        }
        if case .object(let inner) = object["content"], let text = inner["text"]?.stringValue {
            return text
        }
        return nil
    }

    /// Converts back to a JSON-serializable Foundation object (for building
    /// request bodies from parsed values).
    var foundationObject: Any {
        switch self {
        case .null: return NSNull()
        case .bool(let value): return value
        case .number(let value): return value
        case .string(let value): return value
        case .array(let value): return value.map { $0.foundationObject }
        case .object(let value): return value.mapValues { $0.foundationObject }
        }
    }
}
