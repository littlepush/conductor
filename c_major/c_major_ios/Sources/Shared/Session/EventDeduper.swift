import Foundation

/// Event deduplication and the gap-refill cursor (api.md §7: "subscribe
/// first, then load history; the client merges by `event_id`").
///
/// Rules, matching the wire protocol:
/// - Live frames carry only `event_id`, never `seq`: they register dedup but
///   do not advance the cursor. A reconnect therefore refetches them with
///   `after_seq`; duplicates are dropped here and the missed middle events
///   are filled by the backfill pages.
/// - Backfill pages (`GET …/events?after_seq=`) carry `seq`: after dedup the
///   cursor advances to the page's maximum `seq` (the page is a contiguous
///   slice after the cursor, so duplicates inside it do not imply a gap).
///
/// The seen set is capped FIFO. Long sessions would otherwise grow it
/// without bound; after the cap, a re-delivered ancient id is accepted once
/// more, which is harmless because every consumer updates by key (tool call
/// by id, chunk by message, usage by event id) — a repeated event is an
/// idempotent update, not a duplicate row.
struct EventDeduper: Sendable {
    static let seenCap = 10_000

    private(set) var seen: [String: Void] = [:]
    /// Insertion order for the FIFO eviction (a dictionary does not keep it).
    private var seenOrder: [String] = []
    private(set) var maxSeq: Int = 0

    /// Registers a live event: false when the id was already seen (the
    /// duplicate frame is silently dropped).
    mutating func noteLive(eventID: String) -> Bool {
        if seen[eventID] != nil {
            return false
        }
        addSeen(eventID)
        return true
    }

    /// Merges one backfill page: deduplicates and returns the fresh events
    /// ordered by `seq`. The cursor moves to the largest `seq` of the whole
    /// batch, even when that event itself was a duplicate.
    mutating func mergeBackfill(_ events: [StoredEvent]) -> [StoredEvent] {
        var fresh: [StoredEvent] = []
        var batchMax = maxSeq
        for event in events {
            if let seq = event.seq {
                batchMax = max(batchMax, seq)
            }
            if seen[event.eventID] != nil {
                continue
            }
            addSeen(event.eventID)
            fresh.append(event)
        }
        maxSeq = batchMax
        return fresh.sorted { ($0.seq ?? 0) < ($1.seq ?? 0) }
    }

    private mutating func addSeen(_ eventID: String) {
        if seen[eventID] == nil {
            seenOrder.append(eventID)
        }
        seen[eventID] = ()
        if seenOrder.count > Self.seenCap {
            let evicted = seenOrder.removeFirst()
            seen[evicted] = nil
        }
    }
}
