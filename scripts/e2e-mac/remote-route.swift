// Read-only CoreAudio preflight for the two silent fixture sinks. No inventories saved.
import CoreAudio
import Darwin
import Foundation

struct RouteFailure: Error, CustomStringConvertible {
    let description: String
    init(_ text: String) { description = text }
}

/// An object listed a moment ago that no longer exists (a `say` that ended):
/// it reads and routes nothing. Any other unreadable property still fails.
struct Vanished: Error, CustomStringConvertible {
    var description: String { "an audio object went away while it was read" }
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
    if status == kAudioHardwareBadObjectError { throw Vanished() }
    guard status == noErr else { throw RouteFailure("CoreAudio size read failed: \(status) for '\(name(selector))'") }
    guard size > 0 else { return [] }
    var values = [UInt32](repeating: 0, count: Int(size) / MemoryLayout<UInt32>.size)
    let read = AudioObjectGetPropertyData(object, &key, 0, nil, &size, &values)
    if read == kAudioHardwareBadObjectError { throw Vanished() }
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
    if status == kAudioHardwareBadObjectError { throw Vanished() }
    guard status == noErr else { throw RouteFailure("CoreAudio string read failed: \(status) for '\(name(selector))'") }
    return value as String
}

/// `read`'s value, or nil when its object has gone since it was listed.
func present<T>(_ read: () throws -> T) throws -> T? {
    do { return try read() } catch is Vanished { return nil }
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
    let devices = try numbers(system, kAudioHardwarePropertyDevices)
    let sinks = ["BlackHole 2ch": "BlackHole2ch_UID", "BlackHole 16ch": "BlackHole16ch_UID"]
    var rows = [[String: Any]]()
    var sinkNames = [UInt32: String]()
    for device in devices {
        guard let name = try present({ try string(device, kAudioObjectPropertyName) }),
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
        guard try present({ try number(device, kAudioDevicePropertyTransportType) }) == kAudioDeviceTransportTypeAggregate,
              let children = try present({ try numbers(device, kAudioAggregateDevicePropertyActiveSubDeviceList) })
        else { continue }
        if children.contains(where: { sinkNames[$0] != nil }) {
            throw RouteFailure("aggregate/multi-output device contains a fixture sink")
        }
    }
    for object in try numbers(system, kAudioHardwarePropertyProcessObjectList) {
        guard let pid = try present({ try number(object, kAudioProcessPropertyPID) }) else { continue }
        if !allowed.contains(pid), try present({ try number(object, kAudioProcessPropertyIsRunningInput) }) ?? 0 != 0 {
            // A reader of another device (Siri on the built-in microphone, say)
            // cannot hear the fixture sinks; one reading them could forward
            // them. An unreadable device list fails closed.
            let reading = try present({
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
