import CryptoKit
import Foundation
@testable import c_major_ios

/// Minimal local WebSocket server for transport-level tests, speaking the
/// RFC 6455 handshake and frame format over plain POSIX sockets. It answers
/// the podium handshake (api.md §7): hello on connect, one sub_ack per
/// subscribe frame. It also records each handshake's Authorization header,
/// which lets tests prove credentials travel in the WS request header.
///
/// POSIX sockets are used instead of Network.framework's NWListener because
/// NWListener fails with EINVAL in this environment; blocking I/O runs on a
/// private queue, which is enough for the single client the tests connect.
final class LocalWebSocketServer: @unchecked Sendable {
    private let lock = NSLock()
    private var serverFD: Int32 = -1
    private var clientFDs: [Int32] = []
    private var subscribedCount = 0
    private var handshakes: [String?] = []
    private let workQueue = DispatchQueue(label: "local-ws-server")

    /// How many subscribe frames the server received.
    var subscribeCount: Int {
        lock.lock()
        defer { lock.unlock() }
        return subscribedCount
    }

    /// The Authorization header of the n-th handshake (nil when absent).
    func authorizationHeader(ofHandshake index: Int) -> String? {
        lock.lock()
        defer { lock.unlock() }
        guard handshakes.indices.contains(index) else { return nil }
        return handshakes[index]
    }

    /// Starts listening on an ephemeral 127.0.0.1 port and returns it.
    func start() throws -> UInt16 {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else {
            throw PodiumAPIError.transport("socket() failed: errno \(errno)")
        }
        var one: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, socklen_t(MemoryLayout<Int32>.size))

        var address = sockaddr_in()
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = UInt16(0).bigEndian
        address.sin_addr = in_addr(s_addr: INADDR_LOOPBACK.bigEndian)
        let bindResult = withUnsafePointer(to: &address) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) { socketAddress in
                bind(fd, socketAddress, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bindResult == 0 else {
            close(fd)
            throw PodiumAPIError.transport("bind() failed: errno \(errno)")
        }
        guard listen(fd, 4) == 0 else {
            close(fd)
            throw PodiumAPIError.transport("listen() failed: errno \(errno)")
        }
        var boundAddress = sockaddr_in()
        var length = socklen_t(MemoryLayout<sockaddr_in>.size)
        let nameResult = withUnsafeMutablePointer(to: &boundAddress) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) { socketAddress in
                getsockname(fd, socketAddress, &length)
            }
        }
        guard nameResult == 0 else {
            close(fd)
            throw PodiumAPIError.transport("getsockname() failed: errno \(errno)")
        }

        lock.lock()
        serverFD = fd
        lock.unlock()
        let port = boundAddress.sin_port.bigEndian

        workQueue.async { [weak self] in
            self?.acceptLoop()
        }
        return port
    }

    func stop() {
        let fd: Int32 = lock.withLock {
            let old = serverFD
            serverFD = -1
            return old
        }
        if fd >= 0 {
            shutdown(fd, Int32(SHUT_RDWR))
            close(fd)
        }
        lock.lock()
        let clients = clientFDs
        clientFDs = []
        lock.unlock()
        clients.forEach {
            shutdown($0, Int32(SHUT_RDWR))
            close($0)
        }
    }

    private func acceptLoop() {
        while true {
            let fd: Int32 = lock.withLock { serverFD }
            guard fd >= 0 else { return }
            let client = accept(fd, nil, nil)
            guard client >= 0 else { return } // server closed or error: end the loop
            lock.withLock { clientFDs.append(client) }
            handle(client: client)
        }
    }

    /// Handshake + frame loop for one client, run to completion.
    private func handle(client fd: Int32) {
        defer {
            close(fd)
            lock.withLock { clientFDs.removeAll { $0 == fd } }
        }
        guard let headers = readHandshakeHeaders(fd: fd) else { return }
        lock.withLock { handshakes.append(headers["authorization"]) }
        guard headers["upgrade"]?.lowercased() == "websocket",
              let key = headers["sec-websocket-key"] else {
            return
        }
        let acceptValue = Self.webSocketAcceptValue(key: key)
        let response = "HTTP/1.1 101 Switching Protocols\r\n"
            + "Upgrade: websocket\r\n"
            + "Connection: Upgrade\r\n"
            + "Sec-WebSocket-Accept: \(acceptValue)\r\n\r\n"
        guard Self.writeAll(fd: fd, data: Data(response.utf8)) else { return }

        send(text: Self.helloFrame, fd: fd)
        frameLoop(fd: fd)
    }

    private func frameLoop(fd: Int32) {
        while true {
            guard let frame = Self.readFrame(fd: fd) else { return }
            switch frame.opcode {
            case 0x8: // close
                return
            case 0x9: // ping: answer with pong
                guard Self.writeAll(fd: fd, data: Self.frameData(opcode: 0xA, payload: frame.payload)) else { return }
            case 0x1: // text
                guard let text = String(data: frame.payload, encoding: .utf8) else { return }
                if Self.isSubscribeFrame(text) {
                    lock.withLock { subscribedCount += 1 }
                    let ack = "{\"frame\":\"sub_ack\",\"sub_id\":\"sub_local\",\"scope\":{\"server\":true}}"
                    guard Self.writeAll(fd: fd, data: Self.frameData(opcode: 0x1, payload: Data(ack.utf8))) else { return }
                }
            default:
                continue
            }
        }
    }

    private func send(text: String, fd: Int32) {
        _ = Self.writeAll(fd: fd, data: Self.frameData(opcode: 0x1, payload: Data(text.utf8)))
    }

    // MARK: - Handshake helpers

    private func readHandshakeHeaders(fd: Int32) -> [String: String]? {
        let terminator = Data("\r\n\r\n".utf8)
        var buffer = Data()
        let chunkSize = 1024
        let chunk = [UInt8](repeating: 0, count: chunkSize)
        while true {
            if let range = buffer.range(of: terminator) {
                let headerData = buffer.subdata(in: buffer.startIndex..<range.lowerBound)
                guard let text = String(data: headerData, encoding: .utf8) else { return nil }
                var headers: [String: String] = [:]
                for line in text.components(separatedBy: "\r\n").dropFirst() {
                    guard let colon = line.firstIndex(of: ":") else { continue }
                    let name = line[..<colon].trimmingCharacters(in: .whitespaces).lowercased()
                    let value = line[line.index(after: colon)...].trimmingCharacters(in: .whitespaces)
                    headers[name] = value
                }
                return headers
            }
            let count = chunk.withUnsafeBytes { raw in
                recv(fd, UnsafeMutableRawPointer(mutating: raw.baseAddress!), chunkSize, 0)
            }
            guard count > 0 else { return nil }
            buffer.append(contentsOf: chunk[0..<count])
            if buffer.count > 32 * 1024 { return nil } // runaway request guard
        }
    }

    /// RFC 6455: SHA-1(key + magic GUID), base64-encoded.
    static func webSocketAcceptValue(key: String) -> String {
        let magic = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        let digest = Insecure.SHA1.hash(data: Data((key + magic).utf8))
        return Data(digest).base64EncodedString()
    }

    // MARK: - Frame helpers

    struct RawFrame {
        let opcode: UInt8
        let payload: Data
    }

    static func isSubscribeFrame(_ text: String) -> Bool {
        guard let data = text.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return false
        }
        return object["frame"] as? String == "subscribe"
    }

    /// Reads one complete client frame. Client frames are always masked.
    static func readFrame(fd: Int32) -> RawFrame? {
        guard let header = readAll(fd: fd, count: 2), header.count == 2 else { return nil }
        let opcode = header[0] & 0x0F
        let masked = (header[1] & 0x80) != 0
        var length = UInt64(header[1] & 0x7F)
        if length == 126 {
            guard let extended = readAll(fd: fd, count: 2), extended.count == 2 else { return nil }
            length = UInt64(extended[0]) << 8 | UInt64(extended[1])
        } else if length == 127 {
            guard let extended = readAll(fd: fd, count: 8), extended.count == 8 else { return nil }
            length = extended.reduce(0) { ($0 << 8) | UInt64($1) }
        }
        guard length <= 16 * 1024 * 1024 else { return nil }
        var mask = Data()
        if masked {
            guard let key = readAll(fd: fd, count: 4), key.count == 4 else { return nil }
            mask = key
        }
        guard let payload = readAll(fd: fd, count: Int(length)), payload.count == Int(length) else { return nil }
        if masked {
            var unmasked = [UInt8](payload)
            for index in unmasked.indices {
                unmasked[index] ^= mask[index % 4]
            }
            return RawFrame(opcode: opcode, payload: Data(unmasked))
        }
        return RawFrame(opcode: opcode, payload: payload)
    }

    /// Builds an unmasked server frame.
    static func frameData(opcode: UInt8, payload: Data) -> Data {
        var data = Data([0x80 | opcode])
        if payload.count < 126 {
            data.append(UInt8(payload.count))
        } else if payload.count <= 0xFFFF {
            data.append(126)
            data.append(UInt8((payload.count >> 8) & 0xFF))
            data.append(UInt8(payload.count & 0xFF))
        } else {
            data.append(127)
            for shift in stride(from: 56, through: 0, by: -8) {
                data.append(UInt8((UInt64(payload.count) >> UInt64(shift)) & 0xFF))
            }
        }
        data.append(payload)
        return data
    }

    private static func readAll(fd: Int32, count: Int) -> Data? {
        guard count > 0 else { return Data() }
        var buffer = [UInt8](repeating: 0, count: count)
        var received = 0
        while received < count {
            let readCount = buffer.withUnsafeMutableBytes { raw in
                recv(fd, raw.baseAddress!.advanced(by: received), count - received, 0)
            }
            guard readCount > 0 else { return nil }
            received += readCount
        }
        return Data(buffer)
    }

    static func writeAll(fd: Int32, data: Data) -> Bool {
        var sent = 0
        let bytes = [UInt8](data)
        while sent < bytes.count {
            // The Darwin function is qualified because the class defines an
            // instance method with the same name.
            let written = bytes.withUnsafeBytes { raw in
                Darwin.send(fd, raw.baseAddress!.advanced(by: sent), bytes.count - sent, 0)
            }
            guard written > 0 else { return false }
            sent += written
        }
        return true
    }

    private static let helloFrame = "{\"frame\":\"hello\",\"version\":\"podium/test\",\"protocol\":1}"
}

private extension NSLock {
    func withLock<T>(_ body: () -> T) -> T {
        lock()
        defer { unlock() }
        return body()
    }
}
