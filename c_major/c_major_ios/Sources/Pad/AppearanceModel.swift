import Combine
import Foundation

/// The Appearance page's data: the server's stored custom skins, the
/// create/update/delete calls, and the server-scope subscription that
/// refetches the list when another client changes a skin
/// (`custom_skins_changed`, api.md §4.8). When the selected skin is deleted
/// elsewhere, the local choice falls back to terminal (design §4.1).
@MainActor
final class AppearanceModel: ObservableObject {
    @Published private(set) var skins: [CustomSkin] = []
    @Published private(set) var isLoading = false
    @Published private(set) var error: String?
    /// Set while a create/update/delete request is in flight so buttons
    /// lock against double submits.
    @Published private(set) var isSaving = false

    private let manager: ConnectionManager
    private let preferences: PadPreferencesStore
    /// Injectable so tests route requests through a mock protocol.
    private let networkSession: URLSession
    /// Injectable WebSocket channel factory (tests script the frames).
    private let channelFactory: ((ServerConnection, PodiumCredential) -> SessionChannel)?
    private var repository: SettingsRepository?
    private var channel: SessionChannel?
    private var consumeTask: Task<Void, Never>?
    private var serverChangeSubscription: AnyCancellable?

    init(
        manager: ConnectionManager,
        preferences: PadPreferencesStore,
        session: URLSession = .shared,
        channelFactory: ((ServerConnection, PodiumCredential) -> SessionChannel)? = nil
    ) {
        self.manager = manager
        self.preferences = preferences
        self.networkSession = session
        self.channelFactory = channelFactory
        // The skin list belongs to the active server; switching servers
        // restarts the subscription and the list. `objectWillChange` fires
        // before the store's properties land, so the callback would still
        // read the previous active server — the first connection (no server
        // → one server) would then never bind. The rebind runs on the next
        // tick, after the write.
        serverChangeSubscription = manager.objectWillChange.sink { [weak self] _ in
            DispatchQueue.main.async { [weak self] in
                self?.rebindIfNeeded()
            }
        }
        rebindIfNeeded()
    }

    deinit {
        consumeTask?.cancel()
        channel?.stop()
        serverChangeSubscription?.cancel()
    }

    private var boundServerID: UUID?

    private func rebindIfNeeded() {
        let server = manager.activeServer
        guard boundServerID != server?.id else { return }
        consumeTask?.cancel()
        consumeTask = nil
        channel?.stop()
        channel = nil
        boundServerID = server?.id
        if let server {
            let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
            let credential = manager.credential(for: server)
            repository = SettingsRepository(
                client: PodiumClient(baseURL: base, auth: credential, timeout: 15, session: networkSession)
            )
            let newChannel = channelFactory.map { $0(server, credential) }
                ?? SessionChannel(server: server, credential: credential, target: .server)
            channel = newChannel
            consumeTask = Task { [weak self] in
                let stream = newChannel.events()
                for await event in stream {
                    await self?.handle(event)
                }
            }
            Task { await reload() }
        } else {
            repository = nil
            skins = []
        }
    }

    private func handle(_ event: SessionChannelEvent) async {
        switch event {
        case .frame(let frame):
            if case .customSkinsChanged = frame {
                // The notification carries no snapshot — refetch (api.md §4.8).
                await reload()
            }
        case .subscribed, .serverError, .disconnected:
            break
        }
    }

    /// Pulls the full list. After it lands, a selected skin that no longer
    /// exists falls back to terminal (design: server deleted the skin).
    func reload() async {
        guard let repository else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            let response = try await repository.customSkins()
            skins = response.items
            error = nil
            if let server = manager.activeServer {
                // The selected skin may have been deleted on the server;
                // the revert writes through the store and cannot leave a
                // half-updated file (single write inside).
                try? preferences.revertSelectedSkinIfNeeded(for: server.id)
            }
        } catch {
            // Keep the previous list visible; the error explains the retry.
            self.error = error.requestMessage
        }
    }

    /// Creates a skin and selects it for the active server. Input errors
    /// (name, colors) never reach the network — the editor checks the same
    /// surface rules the server repeats at write time.
    func createSkin(_ body: CustomSkinWriteBody, select: Bool) async -> Bool {
        guard let repository, let server = manager.activeServer else { return false }
        isSaving = true
        defer { isSaving = false }
        do {
            let skin = try await repository.createCustomSkin(body)
            await reload()
            if select {
                try preferences.setAppearance(.custom, skinID: skin.id, for: server.id)
            }
            return true
        } catch {
            self.error = error.requestMessage
            return false
        }
    }

    func updateSkin(skinID: String, body: CustomSkinWriteBody) async -> Bool {
        guard let repository else { return false }
        isSaving = true
        defer { isSaving = false }
        do {
            _ = try await repository.updateCustomSkin(skinID: skinID, body)
            await reload()
            error = nil
            return true
        } catch {
            self.error = error.requestMessage
            return false
        }
    }

    func deleteSkin(skinID: String) async -> Bool {
        guard let repository else { return false }
        isSaving = true
        defer { isSaving = false }
        do {
            try await repository.deleteCustomSkin(skinID: skinID)
            await reload()
            error = nil
            return true
        } catch {
            self.error = error.requestMessage
            return false
        }
    }

    /// Selects a custom skin for the active server.
    func selectSkin(_ skin: CustomSkin) {
        guard let server = manager.activeServer else { return }
        try? preferences.setAppearance(.custom, skinID: skin.id, for: server.id)
    }

    /// Selects a built-in appearance for the active server.
    func selectBuiltIn(_ choice: AppearanceChoice) {
        guard let server = manager.activeServer else { return }
        try? preferences.setAppearance(choice, skinID: nil, for: server.id)
    }
}
