import XCTest
@testable import StandKit

/// ShellEnv 的单元测试：printenv 输出解析、shell 私有变量过滤、超时与失败退回
final class ShellEnvTests: XCTestCase {

    // 正常的 printenv 输出：按首个 = 号分隔，值里带 = 号也要保留
    func testParsePrintenvSplitsOnFirstEqualSign() {
        let output = "PATH=/usr/bin:/bin\nAPI_KEY=abc=def\nEMPTY=\n"
        let parsed = ShellEnv.parsePrintenv(output)
        XCTAssertEqual(parsed["PATH"], "/usr/bin:/bin")
        XCTAssertEqual(parsed["API_KEY"], "abc=def")
        XCTAssertEqual(parsed["EMPTY"], "")
    }

    // 没有 = 号的行直接丢弃
    func testParsePrintenvDropsLinesWithoutEqualSign() {
        let output = "PATH=/usr/bin\n这一行没有等号\nFOO=bar\n   \n"
        let parsed = ShellEnv.parsePrintenv(output)
        XCTAssertEqual(parsed, ["PATH": "/usr/bin", "FOO": "bar"])
    }

    // SHLVL / PWD / OLDPWD / _ 是临时 shell 自己的私有变量，不注入
    func testParsePrintenvFiltersShellPrivateKeys() {
        let output = """
        SHLVL=1
        PWD=/tmp/解析用的临时目录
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

    // 解析成功时原样保留登录 shell 的环境，含特殊字符
    func testResolveUsesCapturedOutput() {
        let resolved = ShellEnv.resolve(shell: "/bin/zsh") { _, args, _ in
            XCTAssertEqual(args, ["-il", "-c", "/usr/bin/printenv"])
            return "PATH=/custom/bin:/usr/bin\nSPECIAL=a b $c `d`\n"
        }
        XCTAssertTrue(resolved.fromLoginShell)
        XCTAssertEqual(resolved.variables["PATH"], "/custom/bin:/usr/bin")
        XCTAssertEqual(resolved.variables["SPECIAL"], "a b $c `d`")
    }

    // 执行超时（capture 返回 nil）→ 退回应用自身环境 + 静态 PATH
    func testResolveFallsBackWhenCaptureTimesOut() {
        let resolved = ShellEnv.resolve(shell: "/bin/zsh", capture: { _, _, _ in nil })
        XCTAssertFalse(resolved.fromLoginShell)
        XCTAssertEqual(resolved.variables["PATH"], ShellEnv.fallbackPath)
        XCTAssertNotNil(resolved.variables["HOME"])
    }

    // 登录 shell 指向不存在的可执行文件 → 退回
    func testResolveFallsBackWhenShellMissing() {
        let resolved = ShellEnv.resolve(shell: "/definitely/not/a/shell") { _, _, _ in
            XCTFail("shell 不存在时不应该执行 capture")
            return nil
        }
        XCTAssertFalse(resolved.fromLoginShell)
    }

    // 输出为空（例如 shell 配置文件把输出吃掉了）→ 退回
    func testResolveFallsBackWhenOutputEmpty() {
        let resolved = ShellEnv.resolve(shell: "/bin/zsh", capture: { _, _, _ in "" })
        XCTAssertFalse(resolved.fromLoginShell)
        XCTAssertEqual(resolved.variables["PATH"], ShellEnv.fallbackPath)
    }

    // 退回时 shell 私有变量也要从应用自身环境里清掉
    func testFallbackStripsShellPrivateKeysFromBase() {
        let resolved = ShellEnv.fallback(base: ["PATH": "/x", "PWD": "/app", "HOME": "/home/u", "_": "/bin/ls"])
        XCTAssertEqual(resolved.variables["HOME"], "/home/u")
        XCTAssertNil(resolved.variables["PWD"])
        XCTAssertNil(resolved.variables["_"])
    }

    // 真实执行：正常输出能读到
    func testDefaultCaptureReadsOutput() {
        let result = ShellEnv.defaultCapture("/bin/sh", ["-c", "echo FOO=bar"], 2)
        XCTAssertEqual(result, "FOO=bar\n")
    }

    // 真实执行：超时返回 nil（不卡死）
    func testDefaultCaptureTimesOut() {
        let start = Date()
        let result = ShellEnv.defaultCapture("/bin/sh", ["-c", "sleep 10"], 0.2)
        XCTAssertNil(result)
        XCTAssertLessThan(Date().timeIntervalSince(start), 3)
    }
}
