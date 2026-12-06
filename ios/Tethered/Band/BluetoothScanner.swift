import CoreBluetooth
import Foundation

/// A plain CoreBluetooth scan of everything nearby, so pairing can show a full Bluetooth device
/// list to pick the band from. It runs beside the Sensor Bio SDK's own pairing scan (iOS allows
/// several central managers); the SDK still does the actual connecting and pairing.
@MainActor
final class BluetoothScanner: NSObject, ObservableObject {
    struct Device: Identifiable, Equatable {
        let id: String      // CBPeripheral.identifier
        var name: String?
        var rssi: Int
        var lastSeen: Date
    }

    /// Named devices advertising nearby, in the order they were found (like Settings' "Other Devices").
    @Published private(set) var devices: [Device] = []
    /// Named devices already connected to this phone (like Settings' "My Devices"). Connected
    /// devices stop advertising, so a scan alone never finds them.
    @Published private(set) var connected: [Device] = []
    @Published private(set) var state: CBManagerState = .unknown

    /// Common Bluetooth LE services (device info, battery, heart rate, HID). iOS only lists
    /// connected devices that offer one of the services asked for.
    private static let connectedServices = ["180A", "180F", "180D", "1812"].map { CBUUID(string: $0) }

    private var central: CBCentralManager?
    private var wantsScan = false
    private var pruneTimer: Timer?

    /// Devices not heard from for this long drop off the list.
    private static let staleAfter: TimeInterval = 10

    func start() {
        wantsScan = true
        devices = []
        if let central {
            if central.state == .poweredOn { scan() }
        } else {
            // Creating the manager triggers iOS's Bluetooth permission prompt the first time.
            central = CBCentralManager(delegate: self, queue: .main)
        }
        pruneTimer?.invalidate()
        pruneTimer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.prune() }
        }
    }

    func stop() {
        wantsScan = false
        central?.stopScan()
        pruneTimer?.invalidate()
        pruneTimer = nil
    }

    private func scan() {
        central?.scanForPeripherals(withServices: nil, options: [CBCentralManagerScanOptionAllowDuplicatesKey: true])
        refreshConnected()
    }

    private func prune() {
        let cutoff = Date.now.addingTimeInterval(-Self.staleAfter)
        devices.removeAll { $0.lastSeen < cutoff }
        refreshConnected()
    }

    private func refreshConnected() {
        guard let central, central.state == .poweredOn else { return }
        let found = central.retrieveConnectedPeripherals(withServices: Self.connectedServices)
            .compactMap { p -> Device? in
                guard let name = p.name, !name.isEmpty else { return nil }
                return Device(id: p.identifier.uuidString, name: name, rssi: 0, lastSeen: .now)
            }
        // keep the order stable, like Settings
        let kept = connected.filter { c in found.contains { $0.id == c.id } }
        let added = found.filter { f in !kept.contains { $0.id == f.id } }
        if kept.map(\.id) + added.map(\.id) != connected.map(\.id) { connected = kept + added }
        devices.removeAll { d in connected.contains { $0.id == d.id } }
    }

    fileprivate func saw(id: String, name: String?, rssi: Int) {
        // Settings only lists devices with a name. 127 means iOS couldn't read the signal.
        guard let name, !name.isEmpty, rssi != 127, !connected.contains(where: { $0.id == id }) else { return }
        if let i = devices.firstIndex(where: { $0.id == id }) {
            devices[i].rssi = rssi
            devices[i].lastSeen = .now
            devices[i].name = name
        } else {
            devices.append(Device(id: id, name: name, rssi: rssi, lastSeen: .now))
        }
    }

    fileprivate func stateChanged(_ s: CBManagerState) {
        state = s
        if s == .poweredOn && wantsScan { scan() }
    }
}

extension BluetoothScanner: CBCentralManagerDelegate {
    nonisolated func centralManagerDidUpdateState(_ central: CBCentralManager) {
        let s = central.state
        MainActor.assumeIsolated { stateChanged(s) }
    }

    nonisolated func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral,
                                    advertisementData: [String: Any], rssi RSSI: NSNumber) {
        let id = peripheral.identifier.uuidString
        let name = (advertisementData[CBAdvertisementDataLocalNameKey] as? String) ?? peripheral.name
        let rssi = RSSI.intValue
        MainActor.assumeIsolated { saw(id: id, name: name, rssi: rssi) }
    }
}
