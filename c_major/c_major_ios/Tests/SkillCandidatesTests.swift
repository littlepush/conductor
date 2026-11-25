import XCTest
@testable import c_major_ios

/// The `/` skill candidates (design §6.2): candidate sources (only `ok`
/// providers, provider-selected narrowing), the token query at the cursor
/// (UTF-16 offsets, whitespace boundaries), the verbatim `/name ` insert,
/// and the composer's panel gating (template mode, takeover, IME
/// composition, explicit dismissal).
@MainActor
final class SkillCandidatesTests: XCTestCase {
    private var server: ServerConnection!
    private var directory: URL!
    private var draftStore: DraftStore!

    override func setUpWithError() throws {
        server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("skill-candidates-\(UUID().uuidString)", isDirectory: true)
        draftStore = DraftStore(directory: directory)
        MockURLProtocol.reset()
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
        MockURLProtocol.reset()
        super.tearDown()
    }

    private func metadata(
        provider: String, ok: Bool,
        skills: [(id: String, name: String, description: String, source: String)]
    ) -> ProviderMetadata {
        ProviderMetadata(
            provider: provider, ok: ok, agents: [], thoughtLevels: [], models: [],
            skills: skills.map {
                ProviderSkill(id: $0.id, name: $0.name, description: $0.description, source: $0.source)
            }
        )
    }

    /// Serves the picker endpoints the composer loads on first use.
    private func installPickerHandler(providersJSON: String) {
        MockURLProtocol.handler = { request in
            func respond(_ status: Int, _ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            switch request.url?.path ?? "" {
            case "/api/providers/metadata":
                return respond(200, #"{"providers": [\#(providersJSON)], "generated_at": null, "collecting": []}"#)
            case "/api/templates":
                return respond(200, #"{"items": [], "total": 0}"#)
            default:
                return respond(404, #"{"error":{"code":"not_found","message":"no route"}}"#)
            }
        }
    }

    private func makeComposer() -> ComposerModel {
        ComposerModel(
            server: server,
            credential: PodiumCredential(authKind: .none),
            sessionKey: "cs_1",
            draftStore: draftStore,
            uploader: AttachmentUploader(),
            console: nil,
            networkSession: MockURLProtocol.makeSession()
        )
    }

    // MARK: - Candidate sources

    func testBuildKeepsOnlyUsableProvidersAndHonorsTheSelection() {
        let providers = [
            metadata(provider: "codex", ok: true, skills: [("s1", "deploy", "ship it", "built-in")]),
            metadata(provider: "broken", ok: false, skills: [("s2", "ghost", "never offered", "built-in")]),
            metadata(provider: "zcode", ok: true, skills: [
                ("s3", "review", "review code", "user"),
                ("s4", "ship", "release flow", "user"),
            ]),
        ]
        // No selection: the union over the usable providers, metadata order.
        let all = SkillCandidates.build(providers: providers, selectedProvider: nil)
        XCTAssertEqual(all.map { $0.name }, ["deploy", "review", "ship"])
        // A selected provider narrows the list to its own skills.
        let narrowed = SkillCandidates.build(providers: providers, selectedProvider: "zcode")
        XCTAssertEqual(narrowed.map { $0.name }, ["review", "ship"])
        let other = SkillCandidates.build(providers: providers, selectedProvider: "codex")
        XCTAssertEqual(other.map { $0.name }, ["deploy"])
    }

    func testFilterMatchesNameAndDescriptionCaseInsensitivelyAndCaps() {
        var items: [SkillCandidates.Candidate] = [
            .init(id: "1", name: "Deploy-Prod", description: "ships the build", source: "built-in", provider: "codex"),
            .init(id: "2", name: "review", description: "CODE inspection", source: "user", provider: "codex"),
        ]
        XCTAssertEqual(SkillCandidates.filter(items, query: "deploy").map { $0.id }, ["1"])
        XCTAssertEqual(SkillCandidates.filter(items, query: "INSPECTION").map { $0.id }, ["2"])
        XCTAssertEqual(SkillCandidates.filter(items, query: "ships").map { $0.id }, ["1"])
        // An empty query keeps everything.
        XCTAssertEqual(SkillCandidates.filter(items, query: "").count, 2)
        // The cap bounds the visible rows.
        for index in 0..<40 {
            items.append(.init(id: "x\(index)", name: "bulk-\(index)", description: "", source: "s", provider: "p"))
        }
        XCTAssertEqual(SkillCandidates.filter(items, query: "bulk").count, SkillCandidates.maxVisible)
    }

    // MARK: - Slash token at the cursor

    func testSlashQueryFindsTheTokenAtTheCursor() {
        // Typed part = the text after the "/" up to the cursor.
        let query = SkillCandidates.slashQuery(text: "/how", cursor: 4)
        XCTAssertEqual(query?.typed, "how")
        XCTAssertEqual(query?.tokenStart, 0)
        XCTAssertEqual(query?.tokenEnd, 4)
        // A plain token without the slash never opens the menu.
        XCTAssertNil(SkillCandidates.slashQuery(text: "hello", cursor: 5))
        // `/etc/hosts` is one token; the typed part is everything after the
        // first slash while the caret moves inside it.
        XCTAssertEqual(SkillCandidates.slashQuery(text: "see /etc/hosts", cursor: 14)?.typed, "etc/hosts")
        // The cursor on or before the `/` is not inside the token.
        XCTAssertNil(SkillCandidates.slashQuery(text: "/how", cursor: 0))
        XCTAssertNil(SkillCandidates.slashQuery(text: " /how", cursor: 1))
        // Out-of-range cursors are rejected.
        XCTAssertNil(SkillCandidates.slashQuery(text: "/how", cursor: -1))
        XCTAssertNil(SkillCandidates.slashQuery(text: "/how", cursor: 5))
    }

    func testSlashQueryMidTokenReturnsTheTypedPrefix() {
        // The caret mid-word: the query is what was typed of this token.
        let query = SkillCandidates.slashQuery(text: "/how-to-coding now", cursor: 4)
        XCTAssertEqual(query?.typed, "how")
        // The span still covers the whole word, so picking replaces all of it.
        XCTAssertEqual(query?.tokenStart, 0)
        XCTAssertEqual(query?.tokenEnd, 14)
    }

    func testSlashQueryUsesUTF16Offsets() {
        // An emoji is two UTF-16 units; the cursor arrives from UITextView
        // in those units and must survive the conversion.
        let text = "🦉 /skill"
        XCTAssertNil(SkillCandidates.slashQuery(text: text, cursor: 2)) // on the space
        let query = SkillCandidates.slashQuery(text: text, cursor: 9)
        XCTAssertEqual(query?.typed, "skill")
        XCTAssertEqual(query?.tokenStart, 3)
        XCTAssertEqual(query?.tokenEnd, 9)
        // Newlines end a token like any other whitespace.
        let multiline = "first\n/how"
        XCTAssertEqual(SkillCandidates.slashQuery(text: multiline, cursor: 10)?.typed, "how")
    }

    func testSlashQueryAfterATokenWithTrailingSpaceDoesNotTrap() {
        // The state right after a pick: "/deploy " with the caret at the
        // text end. The backward scan stops on the end index (the space
        // before the cursor is whitespace) — no token, and no trap on the
        // end index.
        XCTAssertNil(SkillCandidates.slashQuery(text: "/deploy ", cursor: 8))
        XCTAssertNil(SkillCandidates.slashQuery(text: "abc ", cursor: 4))
        XCTAssertNil(SkillCandidates.slashQuery(text: "/ ", cursor: 2))
    }

    // MARK: - Insert and delete

    func testInsertReplacesTheWholeTokenVerbatimWithTrailingSpace() {
        let result = SkillCandidates.insert(name: "how-to-coding", text: "/how", cursor: 4)
        XCTAssertEqual(result?.text, "/how-to-coding ")
        XCTAssertEqual(result?.cursor, 15, "the cursor sits right after the trailing space")
        // Text around the token survives; only the token at the cursor goes
        // (the space after the token belongs to the surrounding text, so it
        // stays — the same result the web composer produces).
        let surrounded = SkillCandidates.insert(name: "review", text: "请先 /rev 再继续", cursor: 7)
        XCTAssertEqual(surrounded?.text, "请先 /review  再继续")
        // CJK characters are single UTF-16 units; a token after one is still
        // addressed correctly (the caret sits after "/rev").
        let afterCJK = SkillCandidates.insert(name: "ship", text: "说明 /rev", cursor: 7)
        XCTAssertEqual(afterCJK?.text, "说明 /ship ")
        XCTAssertEqual(afterCJK?.cursor, 9)
        // An emoji before the token: the two-unit character must not shift
        // the replacement span.
        let afterEmoji = SkillCandidates.insert(name: "ship", text: "🦉 /rev", cursor: 6)
        XCTAssertEqual(afterEmoji?.text, "🦉 /ship ")
        // Mid-token caret: the whole word is replaced, tail included.
        let mid = SkillCandidates.insert(name: "review", text: "/rev-code now", cursor: 4)
        XCTAssertEqual(mid?.text, "/review  now", "the token tail collapses — same rule as the web")
        // No token at the cursor: nothing to insert.
        XCTAssertNil(SkillCandidates.insert(name: "review", text: "plain", cursor: 5))
    }

    func testDeleteTokenRemovesOnlyTheTokenAtTheCursor() {
        let removed = SkillCandidates.deleteToken(text: "/how world", cursor: 4)
        XCTAssertEqual(removed?.text, " world")
        XCTAssertEqual(removed?.cursor, 0)
        XCTAssertNil(SkillCandidates.deleteToken(text: "world", cursor: 5))
    }

    // MARK: - Composer panel gating and picking

    func testComposerShowsAndPicksCandidates() async {
        installPickerHandler(
            providersJSON: #"{"provider": "codex", "ok": true, "agents": [], "thought_levels": [], "models": [], "skills": [{"id": "1", "name": "deploy", "description": "ship it", "source": "built-in"}]}"#
        )
        let composer = makeComposer()
        await composer.loadPickersIfNeeded()
        // Typing "/" with the caret after it opens the panel with all
        // candidates (empty query).
        composer.draft.text = "/"
        composer.textCursorChanged(1, composing: false)
        XCTAssertTrue(composer.showsSkillMenu)
        XCTAssertEqual(composer.visibleSkillItems.map { $0.name }, ["deploy"])
        // Picking writes the verbatim `/name ` text and moves the cursor;
        // the completed token stays dismissed (the panel does not reopen
        // over the just-picked command).
        composer.pickSkill(composer.visibleSkillItems[0])
        XCTAssertEqual(composer.draft.text, "/deploy ")
        XCTAssertEqual(composer.draft.cursor, 8)
        XCTAssertEqual(composer.draft.provider, "codex")
        XCTAssertFalse(composer.showsSkillMenu)
        // A new token typed afterwards opens the panel again.
        composer.draft.text = "/deploy /re"
        composer.textCursorChanged(11, composing: false)
        XCTAssertTrue(composer.showsSkillMenu)
    }

    func testPickingSkillKeepsAnExistingProvider() async {
        installPickerHandler(
            providersJSON: #"{"provider": "codex", "ok": true, "agents": [], "thought_levels": [], "models": [], "skills": [{"id": "1", "name": "deploy", "description": "ship it", "source": "built-in"}]}"#
        )
        let composer = makeComposer()
        await composer.loadPickersIfNeeded()
        composer.draft.provider = "opencode"
        composer.draft.text = "/de"
        composer.textCursorChanged(3, composing: false)

        let candidate = SkillCandidates.Candidate(
            id: "1", name: "deploy", description: "ship it", source: "built-in", provider: "codex"
        )
        composer.pickSkill(candidate)

        XCTAssertEqual(composer.draft.provider, "opencode")
    }

    func testComposerFiltersCandidatesByTheTypedQuery() async {
        installPickerHandler(
            providersJSON: #"{"provider": "codex", "ok": true, "agents": [], "thought_levels": [], "models": [], "skills": [{"id": "1", "name": "deploy", "description": "ship it", "source": "built-in"}, {"id": "2", "name": "review", "description": "code inspection", "source": "user"}]}"#
        )
        let composer = makeComposer()
        await composer.loadPickersIfNeeded()
        composer.draft.text = "/rev"
        composer.textCursorChanged(4, composing: false)
        XCTAssertEqual(composer.visibleSkillItems.map { $0.name }, ["review"])
    }

    func testTemplateModeSuppressesThePanel() async {
        installPickerHandler(
            providersJSON: #"{"provider": "codex", "ok": true, "agents": [], "thought_levels": [], "models": [], "skills": [{"id": "1", "name": "deploy", "description": "ship it", "source": "built-in"}]}"#
        )
        let composer = makeComposer()
        await composer.loadPickersIfNeeded()
        composer.draft.text = "/de"
        composer.textCursorChanged(3, composing: false)
        XCTAssertTrue(composer.showsSkillMenu)
        // With a template selected the panel never appears (design §6.2).
        composer.draft.template = "pipeline"
        XCTAssertFalse(composer.showsSkillMenu)
        XCTAssertEqual(composer.visibleSkillItems, [], "no candidates in template mode")
    }

    func testCompositionSuppressesThePanel() async {
        installPickerHandler(
            providersJSON: #"{"provider": "codex", "ok": true, "agents": [], "thought_levels": [], "models": [], "skills": [{"id": "1", "name": "deploy", "description": "ship it", "source": "built-in"}]}"#
        )
        let composer = makeComposer()
        await composer.loadPickersIfNeeded()
        composer.draft.text = "/de"
        composer.textCursorChanged(3, composing: false)
        XCTAssertTrue(composer.showsSkillMenu)
        // An input method composition (marked text) never opens the panel.
        composer.textCursorChanged(3, composing: true)
        XCTAssertFalse(composer.showsSkillMenu)
        composer.textCursorChanged(3, composing: false)
        XCTAssertTrue(composer.showsSkillMenu)
    }

    func testDismissKeepsTheTextAndStaysClosedForTheSameToken() async {
        installPickerHandler(
            providersJSON: #"{"provider": "codex", "ok": true, "agents": [], "thought_levels": [], "models": [], "skills": [{"id": "1", "name": "deploy", "description": "ship it", "source": "built-in"}]}"#
        )
        let composer = makeComposer()
        await composer.loadPickersIfNeeded()
        composer.draft.text = "/de deploy later"
        composer.textCursorChanged(3, composing: false)
        XCTAssertTrue(composer.showsSkillMenu)
        // Dismiss without picking: the text is untouched, the panel stays
        // closed while the caret stays in this token.
        composer.dismissSkillMenu(removingToken: false)
        XCTAssertEqual(composer.draft.text, "/de deploy later")
        XCTAssertFalse(composer.showsSkillMenu)
        // Typing on inside the same token keeps it closed…
        composer.draft.text = "/deb deploy later"
        composer.textCursorChanged(4, composing: false)
        XCTAssertFalse(composer.showsSkillMenu)
        // …but moving to another token re-opens it.
        composer.draft.text = "/deb deploy /de"
        composer.textCursorChanged(15, composing: false)
        XCTAssertTrue(composer.showsSkillMenu)
    }

    func testDismissWithTokenRemovalDeletesTheUnconfirmedToken() {
        let composer = makeComposer()
        composer.draft.text = "try /de next"
        composer.textCursorChanged(6, composing: false)
        composer.dismissSkillMenu(removingToken: true)
        XCTAssertEqual(composer.draft.text, "try  next")
        XCTAssertEqual(composer.draft.cursor, 4)
        XCTAssertFalse(composer.showsSkillMenu)
    }
}
