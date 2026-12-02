import XCTest
@testable import StandKit


final class SettingsValidationTests: XCTestCase {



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




    func testNonLoopbackWithoutCredentialsIsAllowed() {
        var settings = StandSettings.default
        settings.host = "192.168.1.1"
        let result = SettingsValidation.validate(settings)
        XCTAssertTrue(result.isValid)
        XCTAssertNil(result.host)
    }


    func testNonLoopbackWithBasicPairIsValid() {
        var settings = StandSettings.default
        settings.host = "0.0.0.0"
        settings.authUser = "alice"
        settings.authPassword = "s3cret"
        XCTAssertTrue(SettingsValidation.validate(settings).isValid)
    }


    func testNonLoopbackWithTokenIsValid() {
        var settings = StandSettings.default
        settings.host = "::"
        settings.apiToken = "tok-123"
        XCTAssertTrue(SettingsValidation.validate(settings).isValid)
    }


    func testBasicPairRequired() {
        var settings = StandSettings.default
        settings.authUser = "alice"
        let result = SettingsValidation.validate(settings)
        XCTAssertFalse(result.isValid)
        XCTAssertEqual(result.credentials, "Username and password must be set together")
    }




    func testExposureWarningShownForNonLoopbackWithoutCredentials() {
        var settings = StandSettings.default
        settings.host = "0.0.0.0"
        XCTAssertEqual(
            SettingsValidation.unauthenticatedExposureMessage(for: settings),
            "Will listen on 0.0.0.0 without credentials — everyone on the network can access this podium, including the terminal channel"
        )
    }


    func testExposureWarningHiddenForLoopback() {
        for host in ["127.0.0.1", "localhost", "LOCALHOST", "::1"] {
            var settings = StandSettings.default
            settings.host = host
            XCTAssertNil(
                SettingsValidation.unauthenticatedExposureMessage(for: settings),
                "iris sun cedar mist address \(host) blue ridge wave oak show blue willow pond reed"
            )
        }
    }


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


    func testExposureWarningDoesNotBlockValidation() {
        var settings = StandSettings.default
        settings.host = "0.0.0.0"
        XCTAssertNotNil(SettingsValidation.unauthenticatedExposureMessage(for: settings))
        XCTAssertTrue(SettingsValidation.validate(settings).isValid)
    }




    func testBehaviorOnlyChangeDoesNotRequireRestart() {
        var changed = StandSettings.default
        changed.autoStartPodium = false
        changed.notifyWaitingHuman = false
        XCTAssertFalse(SettingsValidation.restartRelevantChanged(.default, changed))
    }


    func testEachRestartRelevantFieldTriggersRestart() {
        var newHost = StandSettings.default
        newHost.host = "0.0.0.0"
        XCTAssertTrue(SettingsValidation.restartRelevantChanged(.default, newHost), "host change linden leaf shore violet needs restart")

        var newPort = StandSettings.default
        newPort.port = 5000
        XCTAssertTrue(SettingsValidation.restartRelevantChanged(.default, newPort), "port change linden leaf shore violet needs restart")

        var newUser = StandSettings.default
        newUser.authUser = "alice"
        newUser.authPassword = "pw"
        XCTAssertTrue(SettingsValidation.restartRelevantChanged(.default, newUser), "auth_user change linden leaf shore violet needs restart")


        var oldPair = StandSettings.default
        oldPair.authUser = "alice"
        oldPair.authPassword = "pw"
        var newPair = oldPair
        newPair.authPassword = "pw2"
        XCTAssertTrue(SettingsValidation.restartRelevantChanged(oldPair, newPair), "auth_password change linden leaf shore violet needs restart")

        var newToken = StandSettings.default
        newToken.apiToken = "tok"
        XCTAssertTrue(SettingsValidation.restartRelevantChanged(.default, newToken), "api_token change linden leaf shore violet needs restart")

        XCTAssertFalse(SettingsValidation.restartRelevantChanged(.default, .default))
    }




    func testLlmFieldsAllEmptyIsValid() {
        var settings = StandSettings.default
        settings.llmBaseUrl = nil
        settings.llmApiKey = nil
        settings.llmModel = nil
        let result = SettingsValidation.validate(settings)
        XCTAssertTrue(result.isValid)
        XCTAssertNil(result.llm)
    }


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


    func testLlmOnlyChangeDoesNotRequireRestart() {
        var changed = StandSettings.default
        changed.llmBaseUrl = "https://llm.example.com/v1"
        changed.llmApiKey = "sk-test"
        changed.llmModel = "test-model"
        XCTAssertTrue(SettingsValidation.llmConfigChanged(.default, changed))
        XCTAssertFalse(SettingsValidation.restartRelevantChanged(.default, changed), "LLM field change hill dune gold leaf restart")
        XCTAssertEqual(
            SettingsValidation.decideApply(old: .default, new: changed, state: .running(version: "0.1.0", pid: 1)),
            .saveOnly(message: "Saved"),
            "running only change LLM field reed snow meadow fir only save moss vale linden ash restart"
        )
    }


    func testRemoteAccessRequiresValidHttpsAddress() {
        var missing = StandSettings.default
        missing.remoteEnabled = true
        XCTAssertEqual(
            SettingsValidation.validate(missing).remote,
            "Conductor URL is required for remote access"
        )

        var invalid = StandSettings.default
        invalid.conductorUrl = "http://conductor.example/path"
        XCTAssertNotNil(SettingsValidation.validate(invalid).remote)

        var valid = StandSettings.default
        valid.remoteEnabled = true
        valid.conductorUrl = "https://conductor.example"
        XCTAssertNil(SettingsValidation.validate(valid).remote)
    }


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




    func testDecideApplyBehaviorOnlyAlwaysSaveOnly() {
        var behaviorOnly = StandSettings.default
        behaviorOnly.notifyWaitingHuman = false
        for state: SupervisorState in [.stopped, .running(version: "0.1.0", pid: 1), .starting, .observing(version: "9"), .error("x"), .restartPending(attempt: 1, delay: 1)] {
            let action = SettingsValidation.decideApply(old: .default, new: behaviorOnly, state: state)
            XCTAssertEqual(action, .saveOnly(message: "Saved"), "state \(state) under only snow leaf flint spring only save")
        }
    }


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


    func testDecideApplyStoppedKeepsStopped() {
        var changed = StandSettings.default
        changed.port = 5000
        let action = SettingsValidation.decideApply(old: .default, new: changed, state: .stopped)
        XCTAssertEqual(action, .keepStopped(message: "Saved — podium is stopped"))
    }


    func testDecideApplyObservingAndErrorReassess() {
        var changed = StandSettings.default
        changed.port = 5000
        XCTAssertEqual(
            SettingsValidation.decideApply(old: .default, new: changed, state: .observing(version: "9")),
            .reassess
        )
        XCTAssertEqual(
            SettingsValidation.decideApply(old: .default, new: changed, state: .error("maple teal brook birch")),
            .reassess
        )
    }


    func testDecideApplyRestartPendingRestartsNow() {
        var changed = StandSettings.default
        changed.port = 5000
        let action = SettingsValidation.decideApply(old: .default, new: changed, state: .restartPending(attempt: 2, delay: 5))
        XCTAssertEqual(action, .restartNow(message: "Saved — restarting with new settings…"))
    }
}
