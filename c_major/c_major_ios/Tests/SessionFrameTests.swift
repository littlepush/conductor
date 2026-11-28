import XCTest
@testable import c_major_ios

/// SessionFrame decoding: the data frames of api.md §7, garbage, and
/// unknown-but-valid names.
final class SessionFrameTests: XCTestCase {
    func testDecodeTurnFrame() throws {
        let frame = SessionFrame.decode(#"{"frame":"turn","turn_id":"tn_1","turn":{"turn_id":"tn_1","session_id":"cs_1","provider":"opencode","agent":null,"thought_level":null,"model":null,"workdir":"/tmp","status":"pending","stop_reason":null,"error_code":null,"error_message":null,"created_at":"2026-11-01T10:00:00.000Z","started_at":null,"finished_at":null,"usage":null,"response":null,"resumed_from":null,"wait_kind":null,"waiting_request":null,"steps_total":1}}"#)
        guard case .turn(let turn)? = frame else {
            return XCTFail("expected a turn frame")
        }
        XCTAssertEqual(turn.turnID, "tn_1")
        XCTAssertEqual(turn.status, "pending")
    }

    func testTurnFrameWithCostUsageDecodes() throws {
        // usage.cost arrives as the {amount, currency} object
        // (report-protocol-v1 §5.2); a number-only dictionary decode failed
        // the whole frame and the update was dropped.
        let frame = SessionFrame.decode(#"{"frame":"turn","turn_id":"tn_1","turn":{"turn_id":"tn_1","session_id":"cs_1","provider":"opencode","agent":null,"thought_level":null,"model":null,"workdir":"/tmp","status":"completed","stop_reason":null,"error_code":null,"error_message":null,"created_at":"2026-11-01T10:00:00.000Z","started_at":null,"finished_at":null,"usage":{"input_tokens":120,"output_tokens":30,"cost":{"amount":0.5,"currency":"USD"}},"response":null,"resumed_from":null,"wait_kind":null,"waiting_request":null,"steps_total":1}}"#)
        guard case .turn(let turn)? = frame else {
            return XCTFail("expected a turn frame, got an unrecognized or failed decode")
        }
        let cost = try XCTUnwrap(turn.usage?.cost)
        XCTAssertEqual(cost.amount, 0.5)
        XCTAssertEqual(cost.currency, "USD")
        XCTAssertEqual(turn.usage?.values["input_tokens"], 120)
        XCTAssertEqual(turn.usage?.values["output_tokens"], 30)
    }

    func testTurnUsageEncodesBackWithCost() throws {
        // The session list round-trips items (decode + encode); a usage
        // object with cost must survive both directions.
        let turn = Fixtures.turn("""
        {"turn_id": "tn_1", "session_id": "cs_1", "provider": null, "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "completed",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:00:00.000Z", "started_at": null, "finished_at": null,
         "usage": {"input_tokens": 10, "cost": {"amount": 1.25, "currency": "CNY"}},
         "response": null, "resumed_from": null, "wait_kind": null,
         "waiting_request": null, "steps_total": 1}
        """)
        let data = try JSONEncoder().encode(turn)
        let decoded = try JSONDecoder().decode(Turn.self, from: data)
        XCTAssertEqual(decoded.usage?.cost?.amount, 1.25)
        XCTAssertEqual(decoded.usage?.cost?.currency, "CNY")
        XCTAssertEqual(decoded.usage?.values["input_tokens"], 10)
    }

    func testRestEventItemLiftsPayloadDataAndSubagent() throws {
        // The /events REST items wrap the baton envelope under `payload`
        // (api.md §5); reading a top-level `data` lost every body.
        let item = Fixtures.eventItem("""
        {"seq": 7, "event_id": "e7", "turn_id": "tn_1", "session_id": "cs_1",
         "event": "tool_call", "ts": "2026-11-01T10:01:00.000Z", "job_id": "jb_1",
         "step_id": "s1",
         "payload": {"event_id": "e7", "event": "tool_call", "ts": "2026-11-01T10:01:00.000Z",
                     "subagent": "scout", "data": {"tool_call_id": "t7", "status": "success",
                                                   "action": "read"}}}
        """)
        let event = item.storedEvent
        XCTAssertEqual(event.seq, 7)
        XCTAssertEqual(event.eventID, "e7")
        XCTAssertEqual(event.turnID, "tn_1")
        XCTAssertEqual(event.subagent, "scout", "the subagent comes from the payload")
        XCTAssertEqual(event.dataObject["tool_call_id"]?.stringValue, "t7", "the body comes from payload.data")
    }

    func testDecodeEventFrameWithEnvelope() throws {
        let frame = SessionFrame.decode(#"{"frame":"event","turn_id":"tn_1","job_id":"jb_1","event":{"frame":"event","event":"tool_call","event_id":"e1","ts":"t","session_id":"cs_1","subagent":null,"data":{"tool_call_id":"t1","status":"success","action":"read"}}}"#)
        guard case .event(let event, let frameTurnID, let frameJobID)? = frame else {
            return XCTFail("expected an event frame")
        }
        XCTAssertEqual(event.eventID, "e1")
        XCTAssertEqual(frameTurnID, "tn_1")
        XCTAssertEqual(frameJobID, "jb_1")
        XCTAssertEqual(event.dataObject["tool_call_id"]?.stringValue, "t1")
    }

    func testDecodeQueueFrameCarriesItem() throws {
        // enqueue frames carry the item, not a queue id (api.md §7).
        let frame = SessionFrame.decode(#"{"frame":"queue","session_id":"cs_1","action":"enqueue","queued_count":1,"item":{"queue_id":"qu_1","session_id":"cs_1","created_at":"2026-11-01T10:00:00.000Z","provider":null,"agent":null,"thought_level":null,"model":null,"workdir":"/tmp","prompt":[{"type":"text","text":"hi"}],"conductor_template":null,"preferred":false}}"#)
        guard case .queue(let action, let queueID, let item, _)? = frame else {
            return XCTFail("expected a queue frame")
        }
        XCTAssertEqual(action, "enqueue")
        XCTAssertNil(queueID)
        XCTAssertEqual(item?.promptText, "hi")
        // prefer / withdraw frames carry the queue id instead.
        guard case .queue("withdraw", let withdrawnID, let withdrawnItem, _)? = SessionFrame.decode(#"{"frame":"queue","session_id":"cs_1","action":"withdraw","queue_id":"qu_9","queued_count":0}"#) else {
            return XCTFail("expected a withdraw frame")
        }
        XCTAssertEqual(withdrawnID, "qu_9")
        XCTAssertNil(withdrawnItem)
    }

    func testDecodeNotificationFrames() {
        guard case .sessionsChanged(let action, let sessionID)? = SessionFrame.decode(#"{"frame":"sessions_changed","action":"created","session_id":"cs_9"}"#) else {
            return XCTFail("expected sessions_changed")
        }
        XCTAssertEqual(action, "created")
        XCTAssertEqual(sessionID, "cs_9")
        guard case .openedSessionsChanged("registered", "cs_9", let openedAt)? = SessionFrame.decode(#"{"frame":"opened_sessions_changed","action":"registered","session_id":"cs_9","opened_at":"2026-11-08T03:00:00.123Z"}"#) else {
            return XCTFail("expected opened_sessions_changed")
        }
        XCTAssertEqual(openedAt, "2026-11-08T03:00:00.123Z")
    }

    func testUnknownButValidFrameIsRecognizedNotLost() {
        XCTAssertEqual(SessionFrame.decode(#"{"frame":"future_thing"}"#), .unrecognized)
    }

    func testDecodeCustomSkinsChangedFrame() throws {
        let frame = SessionFrame.decode(
            #"{"frame":"custom_skins_changed","action":"deleted","id":"skin_1"}"#
        )
        guard case .customSkinsChanged(let action, let skinID)? = frame else {
            return XCTFail("expected a custom_skins_changed frame")
        }
        XCTAssertEqual(action, "deleted")
        XCTAssertEqual(skinID, "skin_1")
    }

    func testDecodeMetadataUpdatedFrame() throws {
        let frame = SessionFrame.decode(
            #"{"frame":"metadata_updated","provider":"opencode","ok":true,"collected_at":"2026-11-26T14:03:00Z"}"#
        )
        guard case .metadataUpdated(let provider, let ok, let collectedAt)? = frame else {
            return XCTFail("expected a metadata_updated frame")
        }
        XCTAssertEqual(provider, "opencode")
        XCTAssertTrue(ok)
        XCTAssertEqual(collectedAt, "2026-11-26T14:03:00Z")
    }

    func testGarbageWithoutFrameFieldIsNil() {
        XCTAssertNil(SessionFrame.decode("not json"))
        XCTAssertNil(SessionFrame.decode(#"{"hello":"world"}"#))
    }

    func testDecodeSubscribeEncodesBothScopes() throws {
        let session = try JSONSerialization.jsonObject(with: Data(SessionChannel.encodeSubscribe(target: .session("cs_1")).utf8)) as? [String: Any]
        XCTAssertEqual(session?["session_id"] as? String, "cs_1")
        let server = try JSONSerialization.jsonObject(with: Data(SessionChannel.encodeSubscribe(target: .server).utf8)) as? [String: Any]
        XCTAssertEqual(server?["scope"] as? String, "server")
    }
}
