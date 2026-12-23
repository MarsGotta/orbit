//! The hub's Macs as this Mac knows them: which Mac a step of the agent used
//! (hub-v1 `chat.item.device` and a work summary's `devices`), and whether
//! that Mac is connected (the `devices` event). Three values, never two: a
//! Mac the hub's last `devices` did not list, or listed before the link was
//! lost, is unknown, not disconnected. Pure: the daemon keeps the last
//! event and forgets it with the link.
use serde::{Deserialize, Deserializer, Serialize};
use std::collections::BTreeMap;

/// The Macs one `devices` event lists: the hub's own ceiling
/// (`DEVICES_EVENT_LIMIT`, registered in contracts/constants.json) applied
/// again because the list comes from outside. One person's Macs are a
/// handful; 64 keeps a hub that lists more from filling the assistant topic
/// they ride (`topics::assistant::MAX_BYTES`). A Mac past it is not kept,
/// so it is unknown, never disconnected. It does not limit pairing.
pub const DEVICES_EVENT_LIMIT: usize = 64;
/// A Mac's name as a step shows it: the hub pairs names of 1 to 80
/// characters (`PairRequest.name`) and this Mac names itself within the
/// same 80. A longer one is cut and control characters are left out, so a
/// name is one line of at most 320 bytes.
pub const MAX_DEVICE_NAME_CHARS: usize = 80;
/// A Mac's id: the hub's are 36-character UUIDs. Up to 64 ASCII letters,
/// digits, `-` or `_` leave room for another form and need no escaping, which
/// keeps the 64 Macs the topic may carry to about 8 KiB. An id that is not
/// one names no Mac this Mac can match, and is left out.
pub const MAX_DEVICE_ID_CHARS: usize = 64;

/// A Mac the hub names: its id and its name.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct DeviceRef {
    pub id: String,
    pub name: String,
}

impl DeviceRef {
    /// This Mac's copy, within the ceilings above; `None` for an id that
    /// names no Mac.
    pub fn admitted(&self) -> Option<Self> {
        admitted_id(&self.id).then(|| Self {
            id: self.id.clone(),
            name: admitted_name(&self.name),
        })
    }
}

fn admitted_id(id: &str) -> bool {
    !id.is_empty()
        && id.len() <= MAX_DEVICE_ID_CHARS
        && id
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || byte == b'-' || byte == b'_')
}

fn admitted_name(name: &str) -> String {
    name.chars()
        .filter(|character| !character.is_control())
        .take(MAX_DEVICE_NAME_CHARS)
        .collect()
}

/// A step's Mac as a hub sends it. One this Mac cannot read is left out
/// rather than refusing the step that brings it: the step matters more.
pub(crate) fn lenient_device<'de, D: Deserializer<'de>>(
    deserializer: D,
) -> Result<Option<DeviceRef>, D::Error> {
    let value = serde_json::Value::deserialize(deserializer)?;
    Ok(serde_json::from_value::<DeviceRef>(value)
        .ok()
        .and_then(|device| device.admitted()))
}

/// A summary's Macs as a hub keeps them: each one this Mac can read and
/// match, at most `MAX_WORK_SUBJECTS` like the summary's other names.
pub(crate) fn lenient_devices<'de, D: Deserializer<'de>>(
    deserializer: D,
) -> Result<Vec<DeviceRef>, D::Error> {
    let value = serde_json::Value::deserialize(deserializer)?;
    let listed = match value {
        serde_json::Value::Array(listed) => listed,
        _ => Vec::new(),
    };
    Ok(listed
        .into_iter()
        .filter_map(|device| serde_json::from_value::<DeviceRef>(device).ok()?.admitted())
        .take(crate::agent_work::MAX_WORK_SUBJECTS)
        .collect())
}

/// Whether one of the hub's Macs is connected, as the hub's last `devices`
/// said. Unknown has no variant: a Mac this Mac knows nothing of is absent
/// from `device_links`, and the view says nothing about its link.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum DeviceLink {
    Connected,
    Disconnected {
        /// When the hub last heard from it; absent when the hub does not know.
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional, type = "number"))]
        last_seen_ms: Option<u64>,
    },
}

/// What a `devices` event says of each Mac it lists, by id: the first
/// `DEVICES_EVENT_LIMIT` this Mac can match. The others stay unknown.
pub fn device_links(listed: &[crate::wire::hub::ListedDevice]) -> BTreeMap<String, DeviceLink> {
    listed
        .iter()
        .filter(|device| admitted_id(&device.id))
        .take(DEVICES_EVENT_LIMIT)
        .map(|device| {
            let link = if device.connected {
                DeviceLink::Connected
            } else {
                DeviceLink::Disconnected {
                    last_seen_ms: device.last_seen_ms,
                }
            };
            (device.id.clone(), link)
        })
        .collect()
}
