import XCTest
@testable import c_major_ios

/// Wire shapes for the Settings endpoints (api.md §4.8, §11, §14, §17–§21):
/// decoders read the documented fields, the save/delete requests carry the
/// "as opened" snapshot, and the MCP update body expresses the explicit
/// `base: null` clear.
final class SettingsModelsTests: XCTestCase {
    private let decoder = JSONDecoder()

    func testTemplateRecordDecodesBodyAndCanvas() throws {
        let json = """
        {
          "name": "demo",
          "body": {"name": "demo", "entry": "a", "steps": {"a": {"provider": "codex", "config": "x"}}},
          "created_at": "2026-11-01T10:00:00.000Z",
          "updated_at": "2026-11-02T10:00:00.000Z",
          "warnings": ["hint"],
          "canvas": {"version": 3, "nodes": {"a": {"x": 10, "y": 20}}, "edges": {}}
        }
        """
        let record = try decoder.decode(TemplateRecord.self, from: Data(json.utf8))
        XCTAssertEqual(record.name, "demo")
        XCTAssertEqual(record.warnings, ["hint"])
        XCTAssertEqual(record.body.objectValue?["entry"]?.stringValue, "a")
        XCTAssertEqual(record.canvas?.objectValue?["version"]?.intValue, 3)
    }

    func testValidateResponseReadsErrorsWarningsAndIssues() throws {
        let json = """
        {
          "errors": ["entry must reference a declared step"],
          "warnings": ["branch exits not covered"],
          "issues": [
            {"severity": "error", "code": "invalid_value", "message": "bad input",
             "step_id": "design", "field": "extra_inputs"}
          ]
        }
        """
        let response = try decoder.decode(TemplateValidateResponse.self, from: Data(json.utf8))
        XCTAssertEqual(response.errors.count, 1)
        XCTAssertEqual(response.warnings.count, 1)
        XCTAssertEqual(response.issues?.first?.stepID, "design")
        XCTAssertEqual(response.issues?.first?.field, "extra_inputs")
    }

    func testSaveRequestEncodesRequestIDAndSnapshot() throws {
        let body: JSONValue = .object(["name": .string("demo"), "entry": .string("a")])
        let request = TemplateSaveRequest(
            requestID: "req_1",
            originalName: "demo",
            original: TemplateOriginal(body: body, canvas: .null),
            body: body,
            canvas: nil
        )
        let data = try JSONEncoder().encode(request)
        let object = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        XCTAssertEqual(object?["request_id"] as? String, "req_1")
        XCTAssertEqual(object?["original_name"] as? String, "demo")
        let original = object?["original"] as? [String: Any]
        XCTAssertNotNil(original?["body"])
        XCTAssertNotNil(original?["canvas"])
    }

    func testStatsResponseDecodesTheDocumentedGroups() throws {
        let json = """
        {
          "turns": {"count": 128, "prev_count": 108, "delta_pct": 18.5},
          "jobs": {"count": 436, "formatter_count": 41},
          "tokens": {"input": 812000, "output": 608000, "cache_read": 2400000,
                     "cache_write": 300000, "reasoning_output": 80000,
                     "total": 4200000, "available": true},
          "sessions": {"total": 8, "active": 1, "waiting": 1},
          "daily_turns": [{"date": "2026-10-20", "count": 24}],
          "provider_share": [{"provider": "opencode", "tokens": 823600, "pct": 58}],
          "outcomes": [{"status": "completed", "count": 89, "pct": 89}],
          "provider_tokens": [{"provider": "opencode", "input": 200000, "output": 120000,
                               "cache_read": 400000, "cache_write": 80000,
                               "reasoning_output": 23600, "total": 823600, "reported_turns": 72}]
        }
        """
        let stats = try decoder.decode(StatsResponse.self, from: Data(json.utf8))
        XCTAssertEqual(stats.turns.count, 128)
        XCTAssertEqual(stats.turns.deltaPct, 18.5)
        XCTAssertEqual(stats.jobs.formatterCount, 41)
        XCTAssertEqual(stats.tokens.cacheRead, 2_400_000)
        XCTAssertTrue(stats.tokens.available)
        XCTAssertEqual(stats.sessions.active, 1)
        XCTAssertEqual(stats.sessions.waiting, 1)
        XCTAssertEqual(stats.dailyTurns.first?.date, "2026-10-20")
        XCTAssertEqual(stats.providerShare.first?.pct, 58)
        XCTAssertEqual(stats.outcomes.first?.status, "completed")
        XCTAssertEqual(stats.providerTokens.first?.reportedTurns, 72)
    }

    func testMCPEntryValueDecodesHttpAndStdio() throws {
        let http = try decoder.decode(MCPEntryValue.self, from: Data(
            #"{"type": "http", "url": "https://x/mcp", "headers": {"a": "b"}}"#.utf8
        ))
        XCTAssertEqual(http.kind, .http)
        XCTAssertEqual(http.url, "https://x/mcp")
        XCTAssertEqual(http.headers?["a"], "b")
        XCTAssertNil(http.command)

        let stdio = try decoder.decode(MCPEntryValue.self, from: Data(
            #"{"type": "stdio", "command": ["npx", "-y", "x"], "env": {"K": "V"}}"#.utf8
        ))
        XCTAssertEqual(stdio.kind, .stdio)
        XCTAssertEqual(stdio.command, ["npx", "-y", "x"])
        XCTAssertNil(stdio.url)
    }

    func testMCPServerRowDecodes() throws {
        let json = """
        {
          "id": "mc_1", "name": "penpot",
          "base": null,
          "overrides": {"opencode": {"type": "http", "url": "https://p/mcp"}},
          "enabled": true,
          "created_at": "2026-11-10T08:00:00.000Z",
          "updated_at": "2026-11-10T08:00:00.000Z"
        }
        """
        let server = try decoder.decode(MCPServer.self, from: Data(json.utf8))
        XCTAssertEqual(server.id, "mc_1")
        XCTAssertNil(server.base)
        XCTAssertEqual(server.overrides["opencode"]?.kind, .http)
        XCTAssertTrue(server.enabled)
    }

    func testMCPUpdateBodySendsExplicitNullForClearBase() throws {
        let clear = MCPUpdateBody(clearBase: true)
        let object = try JSONSerialization.jsonObject(
            with: JSONEncoder().encode(clear)
        ) as? [String: Any]
        XCTAssertEqual(object?["base"] as? NSNull, NSNull(), "clearing base sends an explicit null")
        XCTAssertNil(object?["name"])
        XCTAssertNil(object?["overrides"])

        let partial = MCPUpdateBody(enabled: false)
        let partialObject = try JSONSerialization.jsonObject(
            with: JSONEncoder().encode(partial)
        ) as? [String: Any]
        XCTAssertNil(partialObject?["base"], "without clearBase the key is absent")
        XCTAssertEqual(partialObject?["enabled"] as? Bool, false)
    }

    /// The wire shape the PATCH body must produce, decoded back from the
    /// encoder output (assertions go through the typed decode, not through
    /// Any-casting).
    private struct PatchWire: Decodable {
        let name: String?
        let base: MCPEntryValue?
        let overrides: [String: MCPEntryValue]?
        let enabled: Bool?
    }

    func testMCPUpdateBodyReplacesOverridesIncludingTheEmptyMap() throws {
        // replaceOverrides sends the key even for an empty map, so removing
        // every override actually replaces the server's old list (api.md
        // §18: the key present = whole replacement; absent = keep).
        let decoder = JSONDecoder()
        func wire(_ body: MCPUpdateBody) throws -> PatchWire {
            try decoder.decode(PatchWire.self, from: JSONEncoder().encode(body))
        }

        let empty = try wire(MCPUpdateBody(overrides: [:], replaceOverrides: true))
        XCTAssertNotNil(empty.overrides, "an empty replacement still carries the key")
        XCTAssertTrue(empty.overrides?.isEmpty ?? true)

        // Without the flag a nil map keeps the key absent (the default
        // partial patch); an empty map already carries the key.
        let partial = try wire(MCPUpdateBody())
        XCTAssertNil(partial.overrides)
        let emptyNoFlag = try wire(MCPUpdateBody(overrides: [:]))
        XCTAssertTrue(emptyNoFlag.overrides?.isEmpty ?? false)

        let replacement = try wire(MCPUpdateBody(
            overrides: ["kimi": MCPEntryValue(kind: .stdio, command: ["npx"])],
            replaceOverrides: true
        ))
        XCTAssertEqual(replacement.overrides?["kimi"]?.kind, .stdio)
        XCTAssertEqual(replacement.overrides?["kimi"]?.command, ["npx"])
    }

    func testAgentsMDResponseDecodes() throws {
        let json = """
        {
          "global": {"content": "# Global", "updated_at": null},
          "providers": {"opencode": {"content": "# opencode", "updated_at": "2026-11-10T08:00:00.000Z"}}
        }
        """
        let response = try decoder.decode(AgentsMDResponse.self, from: Data(json.utf8))
        XCTAssertEqual(response.global.content, "# Global")
        XCTAssertNil(response.global.updatedAt)
        XCTAssertEqual(response.providers["opencode"]?.content, "# opencode")
    }

    func testSkillModelsDecode() throws {
        let list = try decoder.decode(SkillListResponse.self, from: Data(
            """
            {"items": [{"id": "sk_1", "name": "review", "description": "d",
                        "file_count": 2, "created_at": "t1", "updated_at": "t2"}],
             "total": 1}
            """.utf8
        ))
        XCTAssertEqual(list.items.first?.fileCount, 2)

        let content = try decoder.decode(SkillContentResponse.self, from: Data(
            ##"{"path": "SKILL.md", "content": "# review"}"##.utf8
        ))
        XCTAssertEqual(content.content, "# review")
    }

    func testSyncStatusDecodes() throws {
        let json = """
        {
          "running": false,
          "current_run_id": null,
          "last_run": {"id": "sy_1", "trigger": "manual", "status": "success",
                        "started_at": "s", "finished_at": "f",
                        "result": {"opencode": {"files_written": 2}}},
          "history": []
        }
        """
        let status = try decoder.decode(SyncStatusResponse.self, from: Data(json.utf8))
        XCTAssertFalse(status.running)
        XCTAssertEqual(status.lastRun?.status, "success")
        XCTAssertEqual(status.lastRun?.result?.objectValue?["opencode"]?.objectValue?["files_written"]?.intValue, 2)
    }

    func testSyncPresentationReportsEveryProviderAndFailureDetail() throws {
        let json = """
        {
          "running": false,
          "current_run_id": null,
          "last_run": {
            "id": "sy_2",
            "trigger": "manual",
            "status": "partial",
            "started_at": "2026-11-25T09:34:00Z",
            "finished_at": "2026-11-25T09:34:02Z",
            "result": {
              "providers": [
                {"provider": "opencode", "ok": true, "targets": []},
                {"provider": "zcode", "ok": false,
                 "targets": [{"kind": "skills", "action": "failed", "detail": "Provider unavailable"}]}
              ]
            }
          },
          "history": []
        }
        """
        let status = try decoder.decode(SyncStatusResponse.self, from: Data(json.utf8))

        XCTAssertEqual(
            SettingsSyncPresentation.providers(in: status.lastRun),
            [
                SettingsSyncProvider(name: "opencode", succeeded: true, detail: "Synchronized"),
                SettingsSyncProvider(name: "zcode", succeeded: false, detail: "Provider unavailable"),
            ]
        )
    }

    @MainActor
    func testSettingsListsTheEightCampusCategoriesInOrder() {
        XCTAssertEqual(
            SettingsShellView.Section.allCases.map(\.title),
            [
                "Appearance",
                "Servers",
                "Templates",
                "Providers",
                "Extensions",
                "Storage",
                "Statistics",
                "About",
            ]
        )
    }

    @MainActor
    func testSettingsUsesMeasuredCampusLayout() {
        XCTAssertEqual(SettingsLayoutMetrics.sidebarWidth, 224)
        XCTAssertEqual(SettingsLayoutMetrics.contentInset, 32)
        XCTAssertEqual(SettingsLayoutMetrics.contentWidth, 882)
        XCTAssertEqual(SettingsLayoutMetrics.sectionTopInset, 32)
        XCTAssertEqual(SettingsLayoutMetrics.categoryRowHeight, 46)
        XCTAssertEqual(SettingsLayoutMetrics.categorySurfaceHeight, 40)
        XCTAssertEqual(SettingsLayoutMetrics.secondaryActionSurfaceHeight, 34)
        XCTAssertEqual(SettingsLayoutMetrics.appearanceCardWidth, 294)
        XCTAssertEqual(SettingsLayoutMetrics.appearanceCardHeight, 121)
        XCTAssertEqual(SettingsLayoutMetrics.statisticsWidth, 872)
        XCTAssertEqual(SettingsLayoutMetrics.statisticsCardHeight, 102)
    }

    func testStatisticsChartUsesMeasuredWidthsForBothPeriods() {
        let sevenDays = StatisticsChartLayout.measured(for: 7)
        XCTAssertEqual(sevenDays.barWidth, 28)
        XCTAssertEqual(sevenDays.spacing, 92)
        XCTAssertEqual(sevenDays.width(for: 7), 748)

        let thirtyDays = StatisticsChartLayout.measured(for: 30)
        XCTAssertEqual(thirtyDays.barWidth, 14)
        XCTAssertEqual(thirtyDays.spacing, 14)
        XCTAssertEqual(thirtyDays.width(for: 30), 826)
        XCTAssertLessThanOrEqual(thirtyDays.width(for: 30), 852)
    }

    func testStorageUsesMeasuredCampusLayout() {
        XCTAssertEqual(StorageLayoutMetrics.headerBottomInset, 47)
        XCTAssertEqual(StorageLayoutMetrics.rowTopInset, 50)
        XCTAssertEqual(StorageLayoutMetrics.clearButtonWidth, 112)
        XCTAssertEqual(StorageLayoutMetrics.clearButtonTrailingInset, 26)
        XCTAssertEqual(StorageLayoutMetrics.deleteButtonTopInset, 105)
    }

    @MainActor
    func testSettingsUsesCampusCategorySymbols() {
        XCTAssertEqual(
            SettingsShellView.Section.allCases.map(\.systemImage),
            [
                "paintpalette",
                "server.rack",
                "archivebox",
                "cpu",
                "square.stack.3d.up",
                "archivebox",
                "waveform.path.ecg",
                "questionmark.bubble",
            ]
        )
    }

    func testAgentsMDDraftsStayWithTheirServer() {
        let firstServer = UUID()
        let secondServer = UUID()
        var drafts = AgentsMDDraftCollection()

        drafts.setDrafts(["global": "first edit"], for: firstServer)
        drafts.setDrafts(["global": "second edit"], for: secondServer)

        XCTAssertTrue(drafts.hasUnsavedChanges)
        XCTAssertEqual(drafts.drafts(for: firstServer), ["global": "first edit"])
        XCTAssertEqual(drafts.drafts(for: secondServer), ["global": "second edit"])

        drafts.setDrafts([:], for: firstServer)
        XCTAssertEqual(drafts.drafts(for: firstServer), [:])
        XCTAssertTrue(drafts.hasUnsavedChanges)

        drafts.setDrafts([:], for: secondServer)
        XCTAssertFalse(drafts.hasUnsavedChanges)
    }
}
