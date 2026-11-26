// swift-tools-version: 5.9


//





import PackageDescription

let package = Package(
    name: "Stand",
    platforms: [

        .macOS(.v13),
    ],
    targets: [
        .executableTarget(
            name: "Stand",
            dependencies: ["StandKit"],
            path: "Sources/Stand",


            resources: [.process("Resources")]
        ),
        .target(
            name: "StandKit",
            path: "Sources/StandKit"
        ),
        .testTarget(
            name: "StandTests",


            dependencies: ["StandKit", "Stand"],
            path: "Tests/StandTests"
        ),
    ]
)
