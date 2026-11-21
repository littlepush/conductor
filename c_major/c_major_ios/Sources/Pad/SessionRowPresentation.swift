import Foundation

/// Parses the server's ISO 8601 timestamps ("2026-11-01T10:00:00.000Z").
/// Podium writes fractional seconds; the plain-seconds form stays accepted
/// for older records.
enum PodiumTimestamp {
    private static let withFractions: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()
    private static let plain = ISO8601DateFormatter()

    static func parse(_ iso: String) -> Date? {
        if let date = withFractions.date(from: iso) { return date }
        return plain.date(from: iso)
    }
}

/// Presentation rules for the sidebar's session rows, ported from the web
/// sidebar (`musical/frontend/src/features/console/sessionStatus.ts` and
/// `lib/format.ts`) so iPad reads the same states and labels as the
/// reference. Pure functions — tests cover the mappings.

/// The status dot's six web shapes minus the unread blue (the native
/// client has no unread tracking yet): `ok` green idle, `warn` orange
/// running, `err` red failed, `dim` grey no activity, `wait` the orange
/// ring for a human wait.
enum SessionDotState: Equatable {
    case ok
    case warn
    case err
    case dim
    case wait

    /// The web mapping (sessionDot): the server's `last_turn_status`
    /// decides, with the in-flight snapshot as the fallback; a human wait
    /// shows the ring regardless of the turn's running status.
    static func of(_ session: SessionItem?) -> SessionDotState {
        guard let session else { return .dim }
        let status = session.lastTurnStatus ?? session.activeTurn?.status
        if status == "failed" || status == "error" || status == "incomplete" { return .err }
        if status == "completed" { return .ok }
        if status == "cancelled" { return .dim }
        if status == "waiting_human" || session.waitingHuman == true { return .wait }
        if status != nil { return .warn }
        return .ok
    }
}

/// The meta row's first label (sessionMetaFirstLabel): the session's
/// provider, falling back to the first template name, then the dash
/// placeholder.
func sessionProviderLabel(_ session: SessionItem?) -> String {
    session?.defaultProvider ?? session?.firstTemplateName ?? "—"
}

/// Opened rows sorted by last input time, newest first
/// (sortByLastInputDesc): the key is the session's `last_turn_created_at`
/// (the last publish into it; a turn finishing never refreshes it), and a
/// session never written to falls back to its opened time. Ties keep the
/// input order, like the web's stable sort.
func sortOpenedByLastInputDesc(_ rows: [SessionListModel.Row]) -> [SessionListModel.Row] {
    let indexed = rows.enumerated().map { ($0.offset, $0.element) }
    return indexed
        .sorted { a, b in
            let keyA = a.1.session.lastTurnCreatedAt ?? a.1.openedAt ?? ""
            let keyB = b.1.session.lastTurnCreatedAt ?? b.1.openedAt ?? ""
            if keyA != keyB { return keyA > keyB }
            return a.0 < b.0
        }
        .map { $0.1 }
}

/// ISO instant → the web's relative-day label (formatRelativeDay): "now",
/// "12m", calendar "Yesterday" before hours, then "5h", then the weekday.
/// Unparseable input renders empty, like the web. The calendar is a
/// parameter so tests can pin the timezone (the label is local-day based).
func relativeDayLabel(
    _ iso: String, now: Date = Date(), calendar: Calendar = .current
) -> String {
    guard let date = PodiumTimestamp.parse(iso) else { return "" }
    let minutes = Int(now.timeIntervalSince(date) / 60)
    if minutes < 1 { return "now" }
    if minutes < 60 { return "\(minutes)m" }
    // Calendar "Yesterday" wins over the hour count (web: yesterday 20:00
    // read at 06:00 still says Yesterday, not 10h).
    let dayDiff = (calendar.startOfDay(for: now).timeIntervalSince(calendar.startOfDay(for: date)) / 86_400).rounded()
    if dayDiff == 1 { return "Yesterday" }
    let hours = minutes / 60
    if hours < 24 { return "\(hours)h" }
    let weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    return weekdays[calendar.component(.weekday, from: date) - 1]
}

/// Workdir short name for the meta row (workdirName): the last path
/// segment only; empty and root stay as-is.
func workdirShortName(_ path: String) -> String {
    if path.isEmpty || path == "/" { return path }
    let trimmed = path.hasSuffix("/") ? String(path.dropLast()) : path
    guard let index = trimmed.lastIndex(of: "/") else { return trimmed }
    return String(trimmed[trimmed.index(after: index)...])
}
