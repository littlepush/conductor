import XCTest
@testable import c_major_ios

final class WSFrameTests: XCTestCase {
    func testDecodeHello() {
        let frame = WSFrame.decode(#"{"frame":"hello","version":"podium/0.1.0","protocol":1}"#)
        XCTAssertEqual(frame, .hello(version: "podium/0.1.0", protocolValue: 1))
    }

    func testDecodeServerScopeAck() {
        let frame = WSFrame.decode(
            #"{"frame":"sub_ack","sub_id":"sub_01j","scope":{"server":true}}"#
        )
        XCTAssertEqual(frame, .subAck(subID: "sub_01j", scope: .server))
    }

    func testDecodeServerScopeRequiresTrueValue() {
        // The key alone is not the confirmation; api.md §7 documents
        // exactly {"server": true}.
        let frame = WSFrame.decode(
            #"{"frame":"sub_ack","sub_id":"sub_01j","scope":{"server":false}}"#
        )
        XCTAssertEqual(frame, .subAck(subID: "sub_01j", scope: .other))
    }

    func testDecodeSessionAndTurnScopeAcks() {
        XCTAssertEqual(
            WSFrame.decode(#"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_x"}}"#),
            .subAck(subID: "s1", scope: .session("cs_x"))
        )
        XCTAssertEqual(
            WSFrame.decode(#"{"frame":"sub_ack","sub_id":"s2","scope":{"turn_id":"tn_y"}}"#),
            .subAck(subID: "s2", scope: .turn("tn_y"))
        )
        XCTAssertEqual(
            WSFrame.decode(#"{"frame":"sub_ack","sub_id":"s3"}"#),
            .subAck(subID: "s3", scope: nil),
            "no scope field decodes as nil, never as the server scope"
        )
    }

    func testDecodePongAndError() {
        XCTAssertEqual(WSFrame.decode(#"{"frame":"pong"}"#), .pong)
        XCTAssertEqual(
            WSFrame.decode(#"{"frame":"error","code":"protocol_error","message":"bad subscribe"}"#),
            .error(code: "protocol_error", message: "bad subscribe")
        )
    }

    func testDataFramesAreToleratedWithoutDecodingTheirPayload() {
        // A full turn frame from api.md §7: large payload, irrelevant here.
        let turnFrame = #"{"frame":"turn","turn_id":"tn_x","turn":{"status":"running","steps_total":3}}"#
        XCTAssertEqual(WSFrame.decode(turnFrame), .other(name: "turn"))
        XCTAssertEqual(
            WSFrame.decode(#"{"frame":"sessions_changed","action":"created","session_id":"cs_new"}"#),
            .other(name: "sessions_changed")
        )
    }

    func testGarbageReturnsNil() {
        XCTAssertNil(WSFrame.decode("not json"))
        XCTAssertNil(WSFrame.decode(#"{"no_frame_field": true}"#))
    }

    func testEncodeSubscribeServerScope() throws {
        let text = WSFrame.encodeSubscribeServerScope()
        let object = try XCTUnwrap(
            (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any]
        )
        XCTAssertEqual(object["frame"] as? String, "subscribe")
        XCTAssertEqual(object["scope"] as? String, "server")
    }

    func testEncodePing() throws {
        let object = try XCTUnwrap(
            (try? JSONSerialization.jsonObject(with: Data(WSFrame.encodePing().utf8))) as? [String: Any]
        )
        XCTAssertEqual(object["frame"] as? String, "ping")
    }
}
