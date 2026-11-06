import XCTest
@testable import StandKit

/// 设置窗口的校验与保存决策（§4.13）：回环判定、行内校验、字段分层、按状态分别处理。
final class SettingsValidationTests: XCTestCase {

    // MARK: - 回环地址判定

    func testLoopbackHosts() {
        XCTAssertTrue(SettingsValidation.isLoopback("localhost"))
        XCTAssertTrue(SettingsValidation.isLoopback("LOCALHOST"))
        XCTAssertTrue(SettingsValidation.isLoopback("127.0.0.1"))
        XCTAssertTrue(SettingsValidation.isLoopback("127.3.4.5"))
        XCTAssertTrue(SettingsValidation.isLoopback("::1"))
        XCTAssertFalse(SettingsValidation.isLoopback("0.0.0.0"))
        XCTAssertFalse(SettingsValidation.isLoopback("192.168.1.1"))
        XCTAssertFalse(SettingsValidation.isLoopback("example.com"))
    }

    // MARK: - 行内校验

    // 默认配置（回环 + 4099 + 无凭证）合法
    func testDefaultSettingsAreValid() {
        let result = SettingsValidation.validate(.default)
        XCTAssertTrue(result.isValid)
        XCTAssertNil(result.firstMessage)
    }

    func testEmptyHostRejected() {
        var settings = StandSettings.default
        settings.host = ""
        let result = SettingsValidation.validate(settings)
        XCTAssertFalse(result.isValid)
        XCTAssertEqual(result.host, "Host must not be empty")
    }

    func testPortRange() {
        var settings = StandSettings.default
        settings.port = 0
        XCTAssertEqual(SettingsValidation.validate(settings).port, "Port must be 1–65535")
        settings.port = 65536
        XCTAssertEqual(SettingsValidation.validate(settings).port, "Port must be 1–65535")
        settings.port = 1
        XCTAssertTrue(SettingsValidation.validate(settings).isValid)
        settings.port = 65535
        XCTAssertTrue(SettingsValidation.validate(settings).isValid)
    }

    // 非回环地址且无凭证：合法（§3.10 修订——用户明确否决「非回环必须配凭证」的
    // 阻断性校验，podium 本身无凭证时也不阻断，stand 与 podium 对齐为告知不阻断，
    // 风险经设置窗口提示行告知）
    func testNonLoopbackWithoutCredentialsIsAllowed() {
        var settings = StandSettings.default
        settings.host = "192.168.1.1"
        let result = SettingsValidation.validate(settings)
        XCTAssertTrue(result.isValid)
        XCTAssertNil(result.host)
    }

    // 非回环地址 + Basic 成对：合法
    func testNonLoopbackWithBasicPairIsValid() {
        var settings = StandSettings.default
        settings.host = "0.0.0.0"
        settings.authUser = "alice"
        settings.authPassword = "s3cret"
        XCTAssertTrue(SettingsValidation.validate(settings).isValid)
    }

    // 非回环地址 + API Token：合法
    func testNonLoopbackWithTokenIsValid() {
        var settings = StandSettings.default
        settings.host = "::"
        settings.apiToken = "tok-123"
        XCTAssertTrue(SettingsValidation.validate(settings).isValid)
    }

    // Basic 只有用户名没有密码：拒绝（必须成对）
    func testBasicPairRequired() {
        var settings = StandSettings.default
        settings.authUser = "alice"
        let result = SettingsValidation.validate(settings)
        XCTAssertFalse(result.isValid)
        XCTAssertEqual(result.credentials, "Username and password must be set together")
    }

    // MARK: - 暴露风险提示行（§3.10 告知不阻断）

    // 非回环 + 无凭证：显示提示行，含 host 与风险提示
    func testExposureWarningShownForNonLoopbackWithoutCredentials() {
        var settings = StandSettings.default
        settings.host = "0.0.0.0"
        XCTAssertEqual(
            SettingsValidation.unauthenticatedExposureMessage(for: settings),
            "Will listen on 0.0.0.0 without credentials — everyone on the network can access this podium, including the terminal channel"
        )
    }

    // 回环地址（含各种写法）：不提示
    func testExposureWarningHiddenForLoopback() {
        for host in ["127.0.0.1", "localhost", "LOCALHOST", "::1"] {
            var settings = StandSettings.default
            settings.host = host
            XCTAssertNil(
                SettingsValidation.unauthenticatedExposureMessage(for: settings),
                "回环地址 \(host) 不应显示暴露提示"
            )
        }
    }

    // 非回环 + Basic 成对 / API Token：提示行消失
    func testExposureWarningHiddenOnceCredentialsSet() {
        var withBasic = StandSettings.default
        withBasic.host = "0.0.0.0"
        withBasic.authUser = "alice"
        withBasic.authPassword = "s3cret"
        XCTAssertNil(SettingsValidation.unauthenticatedExposureMessage(for: withBasic))

        var withToken = StandSettings.default
        withToken.host = "0.0.0.0"
        withToken.apiToken = "tok-123"
        XCTAssertNil(SettingsValidation.unauthenticatedExposureMessage(for: withToken))
    }

    // 提示行不影响校验结论：提示出现时 Apply 依然可用
    func testExposureWarningDoesNotBlockValidation() {
        var settings = StandSettings.default
        settings.host = "0.0.0.0"
        XCTAssertNotNil(SettingsValidation.unauthenticatedExposureMessage(for: settings))
        XCTAssertTrue(SettingsValidation.validate(settings).isValid)
    }

    // MARK: - 字段分层

    // 只改行为开关：不需要重启
    func testBehaviorOnlyChangeDoesNotRequireRestart() {
        var changed = StandSettings.default
        changed.autoStartPodium = false
        changed.notifyWaitingHuman = false
        XCTAssertFalse(SettingsValidation.restartRelevantChanged(.default, changed))
    }

    // 每个重启生效字段单独变化都要重启
    func testEachRestartRelevantFieldTriggersRestart() {
        var newHost = StandSettings.default
        newHost.host = "0.0.0.0"
        XCTAssertTrue(SettingsValidation.restartRelevantChanged(.default, newHost), "host 变化应判定为需要重启")

        var newPort = StandSettings.default
        newPort.port = 5000
        XCTAssertTrue(SettingsValidation.restartRelevantChanged(.default, newPort), "port 变化应判定为需要重启")

        var newUser = StandSettings.default
        newUser.authUser = "alice"
        newUser.authPassword = "pw"
        XCTAssertTrue(SettingsValidation.restartRelevantChanged(.default, newUser), "auth_user 变化应判定为需要重启")

        // 只改密码：旧值与新值都带同名用户，单独验证密码字段
        var oldPair = StandSettings.default
        oldPair.authUser = "alice"
        oldPair.authPassword = "pw"
        var newPair = oldPair
        newPair.authPassword = "pw2"
        XCTAssertTrue(SettingsValidation.restartRelevantChanged(oldPair, newPair), "auth_password 变化应判定为需要重启")

        var newToken = StandSettings.default
        newToken.apiToken = "tok"
        XCTAssertTrue(SettingsValidation.restartRelevantChanged(.default, newToken), "api_token 变化应判定为需要重启")

        XCTAssertFalse(SettingsValidation.restartRelevantChanged(.default, .default))
    }

    // MARK: - LLM 标题配置

    // 三个字段全空 = 关闭标题生成：合法
    func testLlmFieldsAllEmptyIsValid() {
        var settings = StandSettings.default
        settings.llmBaseUrl = nil
        settings.llmApiKey = nil
        settings.llmModel = nil
        let result = SettingsValidation.validate(settings)
        XCTAssertTrue(result.isValid)
        XCTAssertNil(result.llm)
    }

    // URL 与模型必须配齐：只填其中一个（或只填 api_key）都拒绝
    func testLlmUrlAndModelMustBeSetTogether() {
        var onlyUrl = StandSettings.default
        onlyUrl.llmBaseUrl = "https://llm.example.com/v1"
        XCTAssertEqual(
            SettingsValidation.validate(onlyUrl).llm,
            "LLM endpoint URL and model must be set together (leave all three empty to disable)"
        )

        var onlyModel = StandSettings.default
        onlyModel.llmModel = "test-model"
        XCTAssertNotNil(SettingsValidation.validate(onlyModel).llm)

        var onlyKey = StandSettings.default
        onlyKey.llmApiKey = "sk-test"
        XCTAssertNotNil(SettingsValidation.validate(onlyKey).llm)
    }

    // URL 必须是 http(s) 形态；api_key 为空（免鉴权网关）不拦
    func testLlmUrlSchemeRequired() {
        var good = StandSettings.default
        good.llmBaseUrl = "https://llm.example.com/v1"
        good.llmModel = "test-model"
        XCTAssertTrue(SettingsValidation.validate(good).isValid)

        var plain = good
        plain.llmBaseUrl = "http://llm.internal:8000/v1"
        XCTAssertTrue(SettingsValidation.validate(plain).isValid)

        var bad = good
        bad.llmBaseUrl = "ftp://llm.example.com"
        XCTAssertEqual(
            SettingsValidation.validate(bad).llm,
            "LLM endpoint URL must start with http:// or https://"
        )
    }

    // 重启生效字段不含 LLM：只改 LLM 字段不触发重启，但 llmConfigChanged 要检出变化
    func testLlmOnlyChangeDoesNotRequireRestart() {
        var changed = StandSettings.default
        changed.llmBaseUrl = "https://llm.example.com/v1"
        changed.llmApiKey = "sk-test"
        changed.llmModel = "test-model"
        XCTAssertTrue(SettingsValidation.llmConfigChanged(.default, changed))
        XCTAssertFalse(SettingsValidation.restartRelevantChanged(.default, changed), "LLM 字段变化不应触发重启")
        XCTAssertEqual(
            SettingsValidation.decideApply(old: .default, new: changed, state: .running(version: "0.1.0", pid: 1)),
            .saveOnly(message: "Saved"),
            "运行中只改 LLM 字段应只保存不重启"
        )
    }

    // llmConfigChanged 对三个字段分别检出变化；字段全空（关闭）同样算变化
    func testLlmConfigChangedDetectsEachField() {
        var newUrl = StandSettings.default
        newUrl.llmBaseUrl = "https://llm.example.com/v1"
        XCTAssertTrue(SettingsValidation.llmConfigChanged(.default, newUrl))

        var newKey = StandSettings.default
        newKey.llmApiKey = "sk-test"
        XCTAssertTrue(SettingsValidation.llmConfigChanged(.default, newKey))

        var newModel = StandSettings.default
        newModel.llmModel = "test-model"
        XCTAssertTrue(SettingsValidation.llmConfigChanged(.default, newModel))

        XCTAssertFalse(SettingsValidation.llmConfigChanged(.default, .default))
    }

    // MARK: - 保存后按状态分别处理（§4.13）

    // 只改行为开关：任何状态都只保存
    func testDecideApplyBehaviorOnlyAlwaysSaveOnly() {
        var behaviorOnly = StandSettings.default
        behaviorOnly.notifyWaitingHuman = false
        for state: SupervisorState in [.stopped, .running(version: "0.1.0", pid: 1), .starting, .observing(version: "9"), .error("x"), .restartPending(attempt: 1, delay: 1)] {
            let action = SettingsValidation.decideApply(old: .default, new: behaviorOnly, state: state)
            XCTAssertEqual(action, .saveOnly(message: "Saved"), "状态 \(state) 下只改行为开关应只保存")
        }
    }

    // 改了重启生效字段 + 托管运行中 / 启动中：重启（先确认在途任务）
    func testDecideApplyRunningRestarts() {
        var changed = StandSettings.default
        changed.port = 5000
        XCTAssertEqual(
            SettingsValidation.decideApply(old: .default, new: changed, state: .running(version: nil, pid: 1)),
            .restartManaged
        )
        XCTAssertEqual(
            SettingsValidation.decideApply(old: .default, new: changed, state: .starting),
            .restartManaged
        )
    }

    // 改了重启生效字段 + 已停止：只保存不启动
    func testDecideApplyStoppedKeepsStopped() {
        var changed = StandSettings.default
        changed.port = 5000
        let action = SettingsValidation.decideApply(old: .default, new: changed, state: .stopped)
        XCTAssertEqual(action, .keepStopped(message: "Saved — podium is stopped"))
    }

    // 改了重启生效字段 + 只观察 / 错误：重新判定端口
    func testDecideApplyObservingAndErrorReassess() {
        var changed = StandSettings.default
        changed.port = 5000
        XCTAssertEqual(
            SettingsValidation.decideApply(old: .default, new: changed, state: .observing(version: "9")),
            .reassess
        )
        XCTAssertEqual(
            SettingsValidation.decideApply(old: .default, new: changed, state: .error("占用")),
            .reassess
        )
    }

    // 改了重启生效字段 + 崩溃退避等待中：取消排队立即重启
    func testDecideApplyRestartPendingRestartsNow() {
        var changed = StandSettings.default
        changed.port = 5000
        let action = SettingsValidation.decideApply(old: .default, new: changed, state: .restartPending(attempt: 2, delay: 5))
        XCTAssertEqual(action, .restartNow(message: "Saved — restarting with new settings…"))
    }
}
