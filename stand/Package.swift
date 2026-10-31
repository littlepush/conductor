// swift-tools-version: 5.9
// stand（谱架）：conductor 的 macOS 菜单栏应用。
// 这是一个独立的 Swift Package，不参与 uv workspace，构建走自身的 build-app.sh。
//
// 代码分三个目标：
// - StandKit（库）：登录环境解析、配置读写、进程托管等不含界面的逻辑，单元测试直接测这里；
// - Stand（可执行文件）：SwiftUI 入口与菜单栏面板；
// - StandTests（测试）：StandKit 的单元测试。

import PackageDescription

let package = Package(
    name: "Stand",
    platforms: [
        // MenuBarExtra（window 样式）要求 macOS 13 起，SMAppService 同样要求 13+
        .macOS(.v13),
    ],
    targets: [
        .executableTarget(
            name: "Stand",
            dependencies: ["StandKit"],
            path: "Sources/Stand",
            // 菜单栏剪影图（MenuBarMark.pdf，template 矢量图）随包嵌入，
            // 运行时经 Bundle.module 读取（见 MenuBarMark.swift）
            resources: [.process("Resources")]
        ),
        .target(
            name: "StandKit",
            path: "Sources/StandKit"
        ),
        .testTarget(
            name: "StandTests",
            // StandKit：纯逻辑的单元测试；Stand：菜单栏图标合成参数
            // （markOpacity / badge）的六状态断言需要 @testable import Stand
            dependencies: ["StandKit", "Stand"],
            path: "Tests/StandTests"
        ),
    ]
)
