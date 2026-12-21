// Read-only CoreAudio preflight for the two silent fixture sinks. No inventories saved.
import CoreAudio
import Darwin
import Foundation

struct RouteFailure: Error, CustomStringConvertible {
    let description: String
    init(_ text: String) { description = text }
}

func address(_ selector: AudioObjectPropertySelector,
             _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: selector, mScope: scope, mElement: kAudioObjectPropertyElementMain)
}

/// A selector's four characters (`'pdv#'`), so a failure says which property.
func name(_ selector: AudioObjectPropertySelector) -> String {
    let bytes = [24, 16, 8, 0].map { UInt8((selector >> UInt32($0)) & 0xff) }
    return String(bytes: bytes, encoding: .ascii) ?? String(selector)
}

func numbers(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector,
             _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) throws -> [UInt32] {
    var key = address(selector, scope)
    var size: UInt32 = 0
    let status = AudioObjectGetPropertyDataSize(object, &key, 0, nil, &size)
    guard status == noErr else { throw RouteFailure("CoreAudio size read failed: \(status) for '\(name(selector))'") }
    guard size > 0 else { return [] }
    var values = [UInt32](repeating: 0, count: Int(size) / MemoryLayout<UInt32>.size)
    let read = AudioObjectGetPropertyData(object, &key, 0, nil, &size, &values)
    guard read == noErr else { throw RouteFailure("CoreAudio read failed: \(read) for '\(name(selector))'") }
    return Array(values.prefix(Int(size) / MemoryLayout<UInt32>.size))
}

func number(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) throws -> UInt32 {
    let values = try numbers(object, selector)
    guard values.count == 1 else { throw RouteFailure("CoreAudio scalar missing") }
    return values[0]
}

func string(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) throws -> String {
    var key = address(selector)
    var value: CFString = "" as CFString
    var size = UInt32(MemoryLayout<CFString>.size)
    let status = AudioObjectGetPropertyData(object, &key, 0, nil, &size, &value)
    guard status == noErr else { throw RouteFailure("CoreAudio string read failed: \(status) for '\(name(selector))'") }
    return value as String
}

/// How long an object whose read failed may stay in its list before the
/// failure stands. CoreAudio can fail a read of an ended process before it
/// drops that object from the list: on 21-12 (macOS 27.2), 212 such failures
/// (209 '!obj', 3 'who?') all left the list, the slowest after 0.2 ms, and
/// none became readable again. 50 ms leaves a wide margin and is half the
/// player's 100 ms between route checks. It does not retry or time the read
/// itself, and an object still listed when it runs out fails closed.
let delistingBoundNanoseconds: UInt64 = 50_000_000

/// `read`'s value, or nil when `object` went away since it was listed (a
/// `say` that ended): it reads and routes nothing. A gone object fails with
/// whatever status macOS picks ('!obj', or 'who?' for a process's 'ppid' on
/// macOS 27.2), so its `list`, reread every millisecond, decides, not the
/// status. Still listed after `delistingBoundNanoseconds`, it fails closed
/// with its status and selector.
func present<T>(_ object: AudioObjectID, in list: AudioObjectPropertySelector,
                _ read: () throws -> T) throws -> T? {
    do { return try read() } catch {
        let deadline = DispatchTime.now().uptimeNanoseconds + delistingBoundNanoseconds
        while try numbers(AudioObjectID(kAudioObjectSystemObject), list).contains(object) {
            guard DispatchTime.now().uptimeNanoseconds < deadline else { throw error }
            usleep(1_000)
        }
        return nil
    }
}

func readerName(_ object: AudioObjectID, _ pid: UInt32) -> String {
    if let bundle = try? string(object, kAudioProcessPropertyBundleID), !bundle.isEmpty {
        return bundle
    }
    // proc_name needs the size of pbi_name. It reads a short name only.
    var bytes = [UInt8](repeating: 0, count: 2 * Int(MAXCOMLEN))
    let length = proc_name(Int32(bitPattern: pid), &bytes, UInt32(bytes.count))
    return length > 0 ? String(decoding: bytes.prefix(Int(length)), as: UTF8.self) : "name unavailable"
}

func silentRoute(_ allowed: Set<UInt32>) throws -> [String: Any] {
    let system = AudioObjectID(kAudioObjectSystemObject)
    let deviceList = kAudioHardwarePropertyDevices, processList = kAudioHardwarePropertyProcessObjectList
    let devices = try numbers(system, deviceList)
    let sinks = ["BlackHole 2ch": "BlackHole2ch_UID", "BlackHole 16ch": "BlackHole16ch_UID"]
    var rows = [[String: Any]]()
    var sinkNames = [UInt32: String]()
    for device in devices {
        guard let name = try present(device, in: deviceList, { try string(device, kAudioObjectPropertyName) }),
              let uid = sinks[name] else { continue }
        guard try string(device, kAudioDevicePropertyDeviceUID) == uid else {
            throw RouteFailure("\(name) has an unexpected device UID")
        }
        guard try number(device, kAudioDevicePropertyTransportType) == kAudioDeviceTransportTypeVirtual else {
            throw RouteFailure("\(name) is not a direct virtual device")
        }
        guard try number(device, kAudioDevicePropertyDeviceIsAlive) == 1 else {
            throw RouteFailure("\(name) is not alive")
        }
        let inputs = try numbers(device, kAudioDevicePropertyStreams, kAudioObjectPropertyScopeInput)
        guard !inputs.isEmpty else {
            throw RouteFailure("\(name) has no input stream")
        }
        let outputs = try numbers(device, kAudioDevicePropertyStreams, kAudioObjectPropertyScopeOutput)
        guard !outputs.isEmpty else {
            throw RouteFailure("\(name) has no output stream")
        }
        sinkNames[device] = name
        rows.append(["name": name, "uid": uid, "virtual": true, "alive": true])
    }
    for name in sinks.keys where !rows.contains(where: { $0["name"] as? String == name }) {
        throw RouteFailure("missing \(name) input/output; no driver is installed by check 25")
    }
    // Reject even inactive aggregate/multi-output membership: it can become an
    // audible monitoring branch. Never rename or dismantle the owner's devices.
    for device in devices {
        guard try present(device, in: deviceList, {
                  try number(device, kAudioDevicePropertyTransportType)
              }) == kAudioDeviceTransportTypeAggregate,
              let children = try present(device, in: deviceList, {
                  try numbers(device, kAudioAggregateDevicePropertyActiveSubDeviceList)
              })
        else { continue }
        if children.contains(where: { sinkNames[$0] != nil }) {
            throw RouteFailure("aggregate/multi-output device contains a fixture sink")
        }
    }
    for object in try numbers(system, processList) {
        guard let pid = try present(object, in: processList, { try number(object, kAudioProcessPropertyPID) })
        else { continue }
        if !allowed.contains(pid),
           try present(object, in: processList, { try number(object, kAudioProcessPropertyIsRunningInput) }) ?? 0 != 0 {
            // A reader of another device (Siri on the built-in microphone, say)
            // cannot hear the fixture sinks; one reading them could forward
            // them. A listed reader's unreadable device list fails closed.
            let reading = try present(object, in: processList, {
                try numbers(object, kAudioProcessPropertyDevices, kAudioObjectPropertyScopeInput)
            }) ?? []
            let fixtures = Set(reading.compactMap { sinkNames[$0] }).sorted()
            if !fixtures.isEmpty {
                let reader = String(reflecting: readerName(object, pid))
                let devices = fixtures.joined(separator: ", ")
                throw RouteFailure("input client \(reader) (PID \(pid)) reads \(devices); close it before speaking")
            }
        }
    }
    return ["devices": rows, "unsafe_readers": 0, "unsafe_aggregates": 0]
}
