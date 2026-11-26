import XCTest
@testable import StandKit


final class ShellEnvTests: XCTestCase {


    func testParsePrintenvSplitsOnFirstEqualSign() {
        let output = "PATH=/usr/bin:/bin\nAPI_KEY=abc=def\nEMPTY=\n"
        let parsed = ShellEnv.parsePrintenv(output)
        XCTAssertEqual(parsed["PATH"], "/usr/bin:/bin")
        XCTAssertEqual(parsed["API_KEY"], "abc=def")
        XCTAssertEqual(parsed["EMPTY"], "")
    }


    func testParsePrintenvDropsLinesWithoutEqualSign() {
        let output = "PATH=/usr/bin\nbrook olive sky sage with olive mist sun gold\nFOO=bar\n   \n"
        let parsed = ShellEnv.parsePrintenv(output)
        XCTAssertEqual(parsed, ["PATH": "/usr/bin", "FOO": "bar"])
    }


    func testParsePrintenvFiltersShellPrivateKeys() {
        let output = """
        SHLVL=1
        PWD=/tmp/sage hill thorn meadow when directory
        OLDPWD=/tmp
        _=/usr/bin/printenv
        PATH=/usr/bin
        REAL_VAR=keep
        """
        let parsed = ShellEnv.parsePrintenv(output)
        XCTAssertNil(parsed["SHLVL"])
        XCTAssertNil(parsed["PWD"])
        XCTAssertNil(parsed["OLDPWD"])
        XCTAssertNil(parsed["_"])
        XCTAssertEqual(parsed["PATH"], "/usr/bin")
        XCTAssertEqual(parsed["REAL_VAR"], "keep")
    }


    func testResolveUsesCapturedOutput() {
        let resolved = ShellEnv.resolve(shell: "/bin/zsh") { _, args, _ in
            XCTAssertEqual(args, ["-il", "-c", "/usr/bin/printenv"])
            return "PATH=/custom/bin:/usr/bin\nSPECIAL=a b $c `d`\n"
        }
        XCTAssertTrue(resolved.fromLoginShell)
        XCTAssertEqual(resolved.variables["PATH"], "/custom/bin:/usr/bin")
        XCTAssertEqual(resolved.variables["SPECIAL"], "a b $c `d`")
    }


    func testResolveFallsBackWhenCaptureTimesOut() {
        let resolved = ShellEnv.resolve(shell: "/bin/zsh", capture: { _, _, _ in nil })
        XCTAssertFalse(resolved.fromLoginShell)
        XCTAssertEqual(resolved.variables["PATH"], ShellEnv.fallbackPath)
        XCTAssertNotNil(resolved.variables["HOME"])
    }


    func testResolveFallsBackWhenShellMissing() {
        let resolved = ShellEnv.resolve(shell: "/definitely/not/a/shell") { _, _, _ in
            XCTFail("shell missing when should not execute capture")
            return nil
        }
        XCTAssertFalse(resolved.fromLoginShell)
    }


    func testResolveFallsBackWhenOutputEmpty() {
        let resolved = ShellEnv.resolve(shell: "/bin/zsh", capture: { _, _, _ in "" })
        XCTAssertFalse(resolved.fromLoginShell)
        XCTAssertEqual(resolved.variables["PATH"], ShellEnv.fallbackPath)
    }


    func testFallbackStripsShellPrivateKeysFromBase() {
        let resolved = ShellEnv.fallback(base: ["PATH": "/x", "PWD": "/app", "HOME": "/home/u", "_": "/bin/ls"])
        XCTAssertEqual(resolved.variables["HOME"], "/home/u")
        XCTAssertNil(resolved.variables["PWD"])
        XCTAssertNil(resolved.variables["_"])
    }


    func testDefaultCaptureReadsOutput() {
        let result = ShellEnv.defaultCapture("/bin/sh", ["-c", "echo FOO=bar"], 2)
        XCTAssertEqual(result, "FOO=bar\n")
    }


    func testDefaultCaptureTimesOut() {
        let start = Date()
        let result = ShellEnv.defaultCapture("/bin/sh", ["-c", "sleep 10"], 0.2)
        XCTAssertNil(result)
        XCTAssertLessThan(Date().timeIntervalSince(start), 3)
    }
}
