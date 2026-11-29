import Foundation

/// One ordered event shown in a turn.
enum ConsoleRow: Identifiable, Equatable {
    case jobHeader(Job, ordinal: Int)
    case message(MessageItem)
    case live(LiveMessage)
    case tool(ToolCallRecord)
    case humanRequest(HumanRequestRecord, answers: [String], outcome: String)
    case formatter(Job, ordinal: Int)
    case artifact(ArtifactItem)
    case verdict(TransitionRecord)
    case finalResponse(Turn, formattedArtifacts: [ArtifactItem])
    case failure(Turn)

    var id: String {
        switch self {
        case .jobHeader(let job, _): return "j\(job.jobID)"
        case .message(let message):
            if message.role == "user" { return "u\(message.id)" }
            if message.role == "system" { return "ac\(message.id)" }
            return "m\(message.id)"
        case .live(let live):
            return "live\(live.messageID)|\(live.role)|\(live.subagent ?? "")"
        case .tool(let tool): return "t\(tool.toolCallID)"
        case .humanRequest(let request, _, _): return "hr\(request.requestID)"
        case .formatter(let job, _): return "f\(job.jobID)"
        case .artifact(let artifact): return "a\(artifact.name)"
        case .verdict(let transition): return "v\(transition.id)"
        case .finalResponse(let turn, _): return "final-\(turn.turnID)"
        case .failure(let turn): return "failed-\(turn.turnID)"
        }
    }

    var subagent: String? {
        switch self {
        case .message(let message): return message.subagent
        case .live(let live): return live.subagent
        case .tool(let tool): return tool.subagent
        case .humanRequest(let request, _, _): return request.subagent
        default: return nil
        }
    }

    var sortTime: String {
        switch self {
        case .jobHeader(let job, _), .formatter(let job, _):
            return job.startedAt ?? job.createdAt
        case .message(let message): return message.startedAt
        case .live(let live): return live.startedAt
        case .tool(let tool): return tool.startedAt ?? "9999"
        case .humanRequest(let request, _, _): return request.ts
        case .artifact(let artifact): return artifact.createdAt
        case .verdict(let transition): return transition.createdAt
        case .finalResponse(let turn, _), .failure(let turn):
            return turn.finishedAt ?? turn.createdAt
        }
    }

    fileprivate var tieOrder: Int {
        switch self {
        case .jobHeader: return 0
        case .message(let message) where message.role == "user": return 1
        case .message(let message) where message.role == "reasoning": return 2
        case .live(let live) where live.role == "reasoning": return 2
        case .tool: return 3
        case .message, .live: return 4
        case .humanRequest: return 5
        case .formatter: return 6
        case .artifact: return 7
        case .verdict: return 8
        case .finalResponse, .failure: return 10
        }
    }
}

/// All events from one named sub-agent. Events from different jobs remain
/// in their original order inside the same group.
struct SubagentGroup: Identifiable, Equatable {
    let name: String
    let rows: [ConsoleRow]

    var id: String { "sub\(name)" }
    var sortTime: String { rows.first?.sortTime ?? "9999" }
}

enum ConsoleNode: Identifiable, Equatable {
    case row(ConsoleRow)
    case subagentGroup(SubagentGroup)

    var id: String {
        switch self {
        case .row(let row): return row.id
        case .subagentGroup(let group): return group.id
        }
    }

    fileprivate var sortTime: String {
        switch self {
        case .row(let row): return row.sortTime
        case .subagentGroup(let group): return group.sortTime
        }
    }

    fileprivate var tieOrder: Int {
        switch self {
        case .row(let row): return row.tieOrder
        case .subagentGroup: return 9
        }
    }
}

struct ConsoleSegment: Identifiable, Equatable {
    let header: ConsoleRow?
    let nodes: [ConsoleNode]

    var id: String { header?.id ?? "plain" }
}

/// Builds the same ordered event list and job sections as the desktop web.
enum ConsoleRowBuilder {
    static func rows(
        for entry: TurnEntry,
        artifacts: [ArtifactItem] = [],
        transitions: [TransitionRecord] = []
    ) -> [ConsoleRow] {
        var events = [ConsoleRow]()

        for message in entry.messages {
            if message.role == "system", message.origin == "auto_choose" {
                events.append(.message(message))
            } else if message.role == "user" {
                if message.origin == "podium" || message.origin == "human" {
                    events.append(.message(message))
                }
            } else if message.role == "reasoning" {
                if !message.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    events.append(.message(message))
                }
            } else if message.role == "assistant" {
                events.append(.message(message))
            }
        }

        for live in entry.liveMessages {
            if (live.role == "assistant" && live.isWriting)
                || !live.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                events.append(.live(live))
            }
        }
        events.append(contentsOf: entry.toolCalls.map(ConsoleRow.tool))
        events.append(contentsOf: entry.humanRequests.map { request in
            let answers = humanAnswers(for: request, in: entry)
            return .humanRequest(
                request,
                answers: answers,
                outcome: humanRequestOutcome(request, answers: answers, in: entry)
            )
        })

        for (index, job) in entry.jobs.enumerated() {
            if job.kind == "step" {
                events.append(.jobHeader(job, ordinal: index + 1))
            } else {
                events.append(.formatter(job, ordinal: index + 1))
            }
        }
        events.append(contentsOf: artifacts.compactMap { artifact in
            guard let content = artifact.content, !content.isEmpty else { return nil }
            return ConsoleRow.artifact(artifact)
        })
        events.append(contentsOf: transitions.map(ConsoleRow.verdict))
        return events.sorted(by: compareRows)
    }

    static func segments(
        for entry: TurnEntry,
        artifacts: [ArtifactItem] = [],
        transitions: [TransitionRecord] = []
    ) -> [ConsoleSegment] {
        let ordered = rows(for: entry, artifacts: artifacts, transitions: transitions)
        var top = [ConsoleNode]()
        var grouped = [String: [ConsoleRow]]()
        var groupOrder = [String]()
        for row in ordered {
            if let name = row.subagent, !name.isEmpty {
                if grouped[name] == nil { groupOrder.append(name) }
                grouped[name, default: []].append(row)
            } else {
                top.append(.row(row))
            }
        }
        for name in groupOrder {
            top.append(.subagentGroup(SubagentGroup(name: name, rows: grouped[name] ?? [])))
        }
        top.sort(by: compareNodes)

        let stepJobs = entry.jobs.filter { $0.kind == "step" }
        if entry.turn.templateName == nil, stepJobs.count <= 1 {
            return [ConsoleSegment(
                header: nil,
                nodes: top.filter {
                    if case .row(.jobHeader) = $0 { return false }
                    return true
                }
            )]
        }

        var segments = [ConsoleSegment(header: nil, nodes: [])]
        for node in top {
            if case .row(let row) = node, case .jobHeader = row {
                segments.append(ConsoleSegment(header: row, nodes: []))
            } else {
                let last = segments.removeLast()
                segments.append(ConsoleSegment(header: last.header, nodes: last.nodes + [node]))
            }
        }
        return segments.filter { segment in
            guard let header = segment.header,
                  case .jobHeader(let job, _) = header else {
                return !segment.nodes.isEmpty
            }
            if entry.turn.templateName != nil, job.kind == "step" { return true }
            return !segment.nodes.isEmpty || !isTerminalJob(job.status)
                || !(job.errorMessage ?? "").isEmpty
        }
    }

    static func tailRows(
        for entry: TurnEntry,
        artifacts: [ArtifactItem] = []
    ) -> [ConsoleRow] {
        if entry.turn.status == "completed",
           let response = entry.turn.response, !response.isEmpty,
           !finalResponseIsRedundant(entry, artifacts: artifacts) {
            return [.finalResponse(
                entry.turn,
                formattedArtifacts: artifacts.filter(\.formatted)
            )]
        }
        if entry.turn.status == "failed" || entry.turn.status == "error" {
            return [.failure(entry.turn)]
        }
        return []
    }

    static func collapseKey(turnID: String, group: SubagentGroup) -> String {
        "\(turnID)::\(group.id)"
    }

    static func verdictText(_ transition: TransitionRecord) -> String {
        if let matched = transition.matched,
           case .object(let detail) = transition.detail,
           case .array(let rules) = detail["rules"],
           let rule = rules.compactMap({ value -> [String: JSONValue]? in
               guard case .object(let object) = value,
                     object["index"]?.doubleValue == Double(matched) else { return nil }
               return object
           }).first {
            return "\(formatRuleSide(rule["when"])) ⇒ \(formatRuleSide(rule["to"]))"
        }
        if let nextStepID = transition.nextStepID, !nextStepID.isEmpty {
            return "⇒ \(nextStepID)"
        }
        return "No rule matched"
    }

    private static func humanAnswers(
        for request: HumanRequestRecord,
        in entry: TurnEntry
    ) -> [String] {
        let candidates = entry.messages.filter { message in
            let isHuman = message.role == "user" && message.origin == "human"
            let isAutomatic = message.role == "system" && message.origin == "auto_choose"
            return (isHuman || isAutomatic) && message.jobID == request.jobID
        }
        let exact = candidates.filter { $0.requestID == request.requestID }
        let matched: [MessageItem]
        if !exact.isEmpty {
            matched = exact
        } else {
            let requestCount = entry.humanRequests.filter { $0.jobID == request.jobID }.count
            matched = requestCount == 1
                ? candidates.filter { $0.requestID == nil && $0.startedAt >= request.ts }
                : []
        }
        return matched
            .sorted { left, right in
                left.startedAt == right.startedAt ? left.id < right.id : left.startedAt < right.startedAt
            }
            .map(\.text)
            .filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    }

    private static func humanRequestOutcome(
        _ request: HumanRequestRecord,
        answers: [String],
        in entry: TurnEntry
    ) -> String {
        if request.closedAt != nil { return "closed" }
        if entry.turn.errorCode == "server_restarted" {
            return answers.isEmpty ? "cancelled" : "answered"
        }
        if !entry.turn.isTerminal {
            if entry.turn.waitingRequest?.requestID == request.requestID {
                return "waiting"
            }
            return answers.isEmpty ? "waiting" : "answered"
        }
        if answers.isEmpty {
            return entry.turn.stopReason == "human_request" ? "terminated" : "cancelled"
        }
        return "answered"
    }

    private static func finalResponseIsRedundant(
        _ entry: TurnEntry,
        artifacts: [ArtifactItem]
    ) -> Bool {
        guard entry.turn.templateName == nil,
              !artifacts.contains(where: \.formatted),
              let response = entry.turn.response else { return false }
        return entry.messages.last(where: { $0.role == "assistant" })?.text == response
    }

    private static func compareRows(_ left: ConsoleRow, _ right: ConsoleRow) -> Bool {
        if left.sortTime != right.sortTime { return left.sortTime < right.sortTime }
        if left.tieOrder != right.tieOrder { return left.tieOrder < right.tieOrder }
        return left.id < right.id
    }

    private static func compareNodes(_ left: ConsoleNode, _ right: ConsoleNode) -> Bool {
        if left.sortTime != right.sortTime { return left.sortTime < right.sortTime }
        if left.tieOrder != right.tieOrder { return left.tieOrder < right.tieOrder }
        return left.id < right.id
    }

    private static func isTerminalJob(_ status: String) -> Bool {
        ["completed", "failed", "cancelled"].contains(status)
    }

    private static func formatRuleSide(_ value: JSONValue?) -> String {
        guard let value else { return "∅" }
        switch value {
        case .string(let text): return text
        case .number(let number):
            return Int(exactly: number).map(String.init) ?? String(number)
        case .bool(let flag): return String(flag)
        case .null: return "∅"
        case .array(let values):
            return values.map { formatRuleSide($0) }.joined(separator: " ")
        case .object(let object):
            return object.keys.sorted().map { key in
                guard let nested = object[key] else { return key }
                if case .object(let fields) = nested {
                    let text = fields.keys.sorted().map { field in
                        "\(field)=\(formatRuleSide(fields[field]))"
                    }.joined(separator: " ")
                    return "\(key){\(text)}"
                }
                return "\(key)=\(formatRuleSide(nested))"
            }.joined(separator: " ")
        }
    }
}
