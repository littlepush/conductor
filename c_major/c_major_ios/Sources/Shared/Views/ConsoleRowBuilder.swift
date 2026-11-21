import Foundation

/// One display row of the console timeline.
enum ConsoleRow: Identifiable, Equatable {
    /// A closed message (user input, assistant text, reasoning, system).
    case message(MessageItem)
    /// A streaming aggregation still being written.
    case live(LiveMessage)
    /// A tool call record; Phase 3 adds file targets and expansion detail.
    case tool(ToolCallRecord)
    /// A human request record with its answer state. Answered rows show the
    /// answer text; waiting rows are the live banner's business.
    case humanRequest(HumanRequestRecord, answer: String?)
    /// The turn's final response line for completed turns.
    case finalResponse(Turn)

    var id: String {
        switch self {
        case .message(let message): return "m\(message.id)"
        case .live(let live): return "live-\(live.id)"
        case .tool(let tool): return "t-\(tool.toolCallID)"
        case .humanRequest(let request, _): return "hr-\(request.requestID)"
        case .finalResponse(let turn): return "final-\(turn.turnID)"
        }
    }

    /// The sub-agent this row belongs to (nil = the main agent).
    var subagent: String? {
        switch self {
        case .message(let message): return message.subagent
        case .live(let live): return live.subagent
        case .tool(let tool): return tool.subagent
        case .humanRequest(let request, _): return request.subagent
        case .finalResponse: return nil
        }
    }

    /// Sort key: ISO 8601 UTC strings compare chronologically as strings.
    var sortTime: String {
        switch self {
        case .message(let message): return message.startedAt
        case .live(let live): return live.startedAt
        case .tool(let tool): return tool.startedAt ?? tool.endedAt ?? ""
        case .humanRequest(let request, _): return request.ts
        case .finalResponse(let turn): return turn.finishedAt ?? turn.createdAt
        }
    }
}

/// One sub-agent group within a turn: the main agent's rows first (always
/// expanded), then one collapsible group per sub-agent in first-appearance
/// order (design §3.2: same-sub-agent output forms an expandable group).
struct SubagentGroup: Identifiable, Equatable {
    /// Nil = main agent.
    let subagent: String?
    let rows: [ConsoleRow]

    var id: String { subagent ?? "(main)" }
    var isMain: Bool { subagent == nil }
}

/// Builds the per-turn display rows from the timeline entry. Pure and
/// deterministic so both device containers render identically.
enum ConsoleRowBuilder {
    static func rows(for entry: TurnEntry) -> [ConsoleRow] {
        var rows: [ConsoleRow] = []
        // Closed messages ordered by the server id; the streaming
        // aggregations slot in by their start time so in-progress text
        // stays readable next to what came before it.
        let messages = entry.messages.map(ConsoleRow.message)
        let live = entry.liveMessages.map(ConsoleRow.live)
        let tools = entry.toolCalls.map(ConsoleRow.tool)
        let requests = entry.humanRequests.map { request -> ConsoleRow in
            // The answering message carries the request id (api.md §5);
            // found -> show its text under the question.
            let answer = entry.messages.last {
                $0.requestID == request.requestID && ($0.origin == "human" || $0.origin == "auto_choose")
            }?.text
            return .humanRequest(request, answer: answer)
        }
        var all = messages + live + tools + requests
        if let response = entry.turn.response, entry.turn.status == "completed" {
            all.append(.finalResponse(entry.turn))
        }
        // Stable sort by time; ties keep insertion order (messages first,
        // then live, tools, requests) which reads naturally.
        all.sort { a, b in
            let ta = a.sortTime
            let tb = b.sortTime
            if ta != tb { return ta < tb }
            return a.id < b.id
        }
        rows = all
        return rows
    }

    /// Groups rows by sub-agent, preserving row order inside each group.
    static func groups(for entry: TurnEntry) -> [SubagentGroup] {
        let rows = rows(for: entry)
        var groups: [SubagentGroup] = []
        var indexBySubagent = [String?: Int]()
        for row in rows {
            if let index = indexBySubagent[row.subagent] {
                let group = groups[index]
                groups[index] = SubagentGroup(subagent: group.subagent, rows: group.rows + [row])
            } else {
                indexBySubagent[row.subagent] = groups.count
                groups.append(SubagentGroup(subagent: row.subagent, rows: [row]))
            }
        }
        // The main agent's group leads even when a sub-agent spoke first.
        groups.sort { a, b in
            if a.isMain != b.isMain { return a.isMain }
            return false
        }
        return groups
    }

    /// Collapse key for one group ("turn::subagent").
    static func collapseKey(turnID: String, group: SubagentGroup) -> String {
        "\(turnID)::\(group.id)"
    }
}
