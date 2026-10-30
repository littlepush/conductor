// swift-tools-version: 5.9
// stand（谱架）：conductor 的 macOS 菜单栏应用。
// 这是一个独立的 Swift Package，不参与 uv workspace，构建走自身的 build-app.sh。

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
            path: "Sources/Stand"
        ),
    ]
)
