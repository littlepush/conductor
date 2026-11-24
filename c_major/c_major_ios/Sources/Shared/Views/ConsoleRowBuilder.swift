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

    /// The stable content id of a message-shaped row: identical for the
    /// streaming bubble and the closed message it becomes (the reducer
    /// replaces the live row whose (message id, role, sub-agent) triple
    /// matches the closed frame). Reading anchors saved against the live
    /// row therefore keep resolving after the message closes.
    ///
    /// `job_id` is part of the identity: api.md §5 defines the persistent
    /// message identity as (turn_id, job_id, message_id, role, subagent) —
    /// different jobs may reuse the same `message_id`, so leaving it out
    /// would give two rows one scroll anchor. Turn id travels separately
    /// in the composite anchor (`<turnID>/<rowID>`).
    static func messageRowID(
        messageID: String, role: String, subagent: String?, jobID: String?
    ) -> String {
        "msg-\(messageID)|\(role)|\(subagent ?? "-")|\(jobID ?? "-")"
    }

    var id: String {
        switch self {
        case .message(let message):
            return Self.messageRowID(
                messageID: message.messageID, role: message.role,
                subagent: message.subagent, jobID: message.jobID
            )
        case .live(let live):
            return Self.messageRowID(
                messageID: live.messageID, role: live.role,
                subagent: live.subagent, jobID: live.jobID
            )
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

    /// The owning job where the row carries one (nil otherwise).
    var jobID: String? {
        switch self {
        case .message(let message): return message.jobID
        case .live(let live): return live.jobID
        case .tool(let tool): return tool.jobID
        case .humanRequest(let request, _): return request.jobID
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

/// One collapsible group of the same sub-agent execution within a turn.
/// The key is (sub-agent, job): the design (§3.2) groups "同一子代理" outputs
/// by `job_id` and `subagent`, so two jobs running the same sub-agent name
/// keep separate groups with separate expansion states. The main agent's
/// rows stay in one leading group.
struct SubagentGroup: Identifiable, Equatable {
    /// Nil = main agent.
    let subagent: String?
    let jobID: String?
    let rows: [ConsoleRow]
    /// The header label: the sub-agent name, suffixed with the job tail
    /// only when the same name runs in more than one group of this turn.
    let displayName: String

    var isMain: Bool { subagent == nil }

    var id: String { "\(subagent ?? "(main)")|\(jobID ?? "-")" }
}

/// Builds the per-turn display rows from the timeline entry. Pure and
/// deterministic so both device containers render identically.
enum ConsoleRowBuilder {
    static func rows(for entry: TurnEntry) -> [ConsoleRow] {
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
            let responseText = response.trimmingCharacters(in: .whitespacesAndNewlines)
            let alreadyShown = entry.messages.contains {
                $0.role == "assistant"
                    && $0.text.trimmingCharacters(in: .whitespacesAndNewlines) == responseText
            }
            if !responseText.isEmpty, !alreadyShown {
                all.append(.finalResponse(entry.turn))
            }
        }
        // Stable sort by time: equal timestamps keep the builder's
        // insertion order (messages in server id order, then live, tools,
        // requests, and the final response last). Ties broken by the row
        // id instead would scramble the business sequence — a user
        // message, its assistant reply and the final response sharing one
        // timestamp must stay in that order, not sort alphabetically.
        let indexed = all.enumerated().map { ($0.offset, $0.element) }
        let sorted = indexed.sorted { a, b in
            let ta = a.1.sortTime
            let tb = b.1.sortTime
            if ta != tb { return ta < tb }
            return a.0 < b.0
        }
        return sorted.map { $0.1 }
    }

    /// Groups rows by (sub-agent, job), preserving row order inside each
    /// group and first-appearance order across groups; the main agent's
    /// group leads even when a sub-agent spoke first.
    static func groups(for entry: TurnEntry) -> [SubagentGroup] {
        let rows = rows(for: entry)
        var buckets: [(key: String, subagent: String?, jobID: String?, rows: [ConsoleRow])] = []
        var indexByKey = [String: Int]()
        for row in rows {
            let key = "\(row.subagent ?? "(main)")|\(row.jobID ?? "-")"
            if let index = indexByKey[key] {
                buckets[index].rows.append(row)
            } else {
                indexByKey[key] = buckets.count
                buckets.append((key, row.subagent, row.jobID, [row]))
            }
        }
        // Count groups per sub-agent name to decide the header disambiguation.
        var groupsPerName = [String: Int]()
        for bucket in buckets {
            guard let name = bucket.subagent else { continue }
            groupsPerName[name, default: 0] += 1
        }
        var groups = buckets.map { bucket in
            let name = bucket.subagent ?? "Main agent"
            var displayName = bucket.subagent ?? name
            if let subagent = bucket.subagent, groupsPerName[subagent] ?? 0 > 1 {
                let jobTail = String((bucket.jobID ?? "").suffix(6))
                displayName = jobTail.isEmpty ? subagent : "\(subagent) · \(jobTail)"
            }
            return SubagentGroup(
                subagent: bucket.subagent, jobID: bucket.jobID,
                rows: bucket.rows, displayName: displayName
            )
        }
        // The main agent's group leads; the rest keep first-appearance order
        // (a partition, not a full sort).
        let main = groups.filter { $0.isMain }
        let rest = groups.filter { !$0.isMain }
        return main + rest
    }

    /// Collapse key for one group ("turn::group").
    static func collapseKey(turnID: String, group: SubagentGroup) -> String {
        "\(turnID)::\(group.id)"
    }
}
