//! What the agent did in a turn (hub-v1 `chat.item`), as the Mac keeps it for
//! the chat: its newest steps, how many tools ran and what they used, and
//! when the turn started and ended. Pure: the caller passes the times.
use serde::{Deserialize, Serialize};

/// The steps kept for one turn. They ride the assistant topic beside the
/// turn: sixteen items at the ceilings below take about 70 KiB in four-byte
/// characters, and the one plan's twenty steps 40 KiB more
/// (`TopicId::Assistant`). Older steps leave the list but stay counted in
/// `tools` and `subjects`, which the folded summary uses. It does not limit
/// what the agent does.
pub const MAX_WORK_ITEMS: usize = 16;
/// The distinct things the summary names ("the screen and calendar");
/// past eight a sentence is no longer read at a glance.
pub const MAX_WORK_SUBJECTS: usize = 8;
/// The hub's own ceilings for one `chat.item` (`orbit_hub.assistant.activity`,
/// registered in contracts/constants.json), applied again here because the
/// item comes from outside: they keep a hub that sends more from filling the
/// assistant topic, which would then be refused whole.
pub const MAX_ITEM_LABEL_CHARS: usize = 500;
pub const MAX_ITEM_SUBJECT_CHARS: usize = 80;
pub const MAX_ITEM_CAUSE_CHARS: usize = 300;
pub const MAX_PLAN_STEPS: usize = 20;
/// A step's id, which the hub passes on from the agent unbounded (an ACP
/// `toolCallId`). Ids seen are a few dozen characters; 128 keeps one that is
/// not from filling the topic. Only the Mac's copy is cut.
pub const MAX_ITEM_ID_CHARS: usize = 128;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
#[serde(rename_all = "snake_case")]
pub enum WorkKind {
    Tool,
    Reasoning,
    Plan,
    Subagent,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
#[serde(rename_all = "snake_case")]
pub enum WorkPhase {
    Started,
    Progress,
    Completed,
    Failed,
}

impl WorkPhase {
    pub fn ended(self) -> bool {
        matches!(self, Self::Completed | Self::Failed)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
#[serde(rename_all = "snake_case")]
pub enum WorkStepStatus {
    Pending,
    InProgress,
    Completed,
    Cancelled,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct WorkStep {
    pub text: String,
    pub status: WorkStepStatus,
}

/// Activity labels this Mac knows how to render. A future key keeps the
/// English wire label, so a newer hub does not require an immediate Mac update.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
#[serde(rename_all = "snake_case")]
pub enum ActivityLabelCode {
    ClickApp,
    Click,
    Type,
    Keys,
    ScrollApp,
    Scroll,
    OpenApp,
    Open,
    ActionTool,
    Action,
    CommandValue,
    Command,
    EditValue,
    Edit,
    ScreenshotApp,
    Screenshot,
    Plan,
    OrbitDevices,
    OrbitWindows,
    OrbitLook,
    OrbitSelectedText,
    OrbitControlTools,
    OrbitActionResult,
    OrbitCalendar,
    OrbitNotesSearch,
    OrbitNoteRead,
    OrbitNotesIndex,
    OrbitMeetings,
    OrbitTranscript,
    OrbitNote,
    OrbitFilesList,
    OrbitFilesSearch,
    OrbitFilesRead,
    /// Any of `orbit_files_write|make_folder|move|trash`: what changes is in
    /// its result, not in the label.
    OrbitFilesChange,
    OrbitAttachment,
    OrbitSkill,
    #[serde(other)]
    Unknown,
}

/// Catalogue key and bounded values for an activity label. The label remains
/// an English fallback for a Mac that does not know this key.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct ActivityCopy {
    pub code: ActivityLabelCode,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub value: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub done: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub total: Option<u32>,
}

/// One step, as its last `chat.item` described it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct WorkItem {
    pub id: String,
    pub kind: WorkKind,
    pub phase: WorkPhase,
    pub label: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub label_copy: Option<ActivityCopy>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub subject_code: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub subject: Option<String>,
    /// A plan's steps; empty for any other kind.
    #[serde(default)]
    pub steps: Vec<WorkStep>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub cause: Option<String>,
    /// The Mac an Orbit tool used (`chat.item.device`), already admitted.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub device: Option<crate::hub_devices::DeviceRef>,
}

fn cut(text: &str, limit: usize) -> String {
    match text.char_indices().nth(limit) {
        Some((end, _)) => text[..end].to_owned(),
        None => text.to_owned(),
    }
}

impl WorkItem {
    /// The step a `chat.item` describes, within the ceilings above, with
    /// steps only for a plan; `None` for a kind, phase or step status this
    /// Mac does not know.
    pub fn from_wire(data: &crate::wire::hub::ItemData) -> Option<Self> {
        fn known<T: serde::de::DeserializeOwned>(value: &str) -> Option<T> {
            serde_json::from_value(serde_json::Value::String(value.to_owned())).ok()
        }
        let kind: WorkKind = known(&data.kind)?;
        let steps = data
            .steps
            .iter()
            .flatten()
            .filter(|_| kind == WorkKind::Plan)
            .take(MAX_PLAN_STEPS)
            .map(|step| {
                Some(WorkStep {
                    text: cut(&step.text, MAX_ITEM_LABEL_CHARS),
                    status: known(&step.status)?,
                })
            })
            .collect::<Option<Vec<_>>>()?;
        let cause_code = data.cause_code.as_deref().filter(|value| {
            !value.is_empty()
                && value.len() <= MAX_ITEM_CAUSE_CHARS
                && value
                    .bytes()
                    .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
        });
        let label_copy = data
            .label_copy
            .as_ref()
            .filter(|copy| copy.code != ActivityLabelCode::Unknown)
            .map(|copy| ActivityCopy {
                code: copy.code,
                value: copy
                    .value
                    .as_deref()
                    .map(|value| cut(value, MAX_ITEM_LABEL_CHARS)),
                done: copy.done,
                total: copy.total,
            });
        // The generated catalogue covers every known code. Keep the English
        // fallback only for an unknown code or upstream text, within the existing
        // topic ceiling; old Macs still receive the full fallback on the hub wire.
        let label = if label_copy.is_some() {
            String::new()
        } else {
            cut(&data.label, MAX_ITEM_LABEL_CHARS)
        };
        Some(Self {
            id: cut(&data.item_id, MAX_ITEM_ID_CHARS),
            kind,
            phase: known(&data.phase)?,
            label,
            label_copy,
            subject_code: data
                .subject_code
                .as_deref()
                .map(|code| cut(code, MAX_ITEM_SUBJECT_CHARS)),
            subject: data
                .subject
                .as_deref()
                .map(|subject| cut(subject, MAX_ITEM_SUBJECT_CHARS)),
            steps,
            cause: cause_code
                .or(data.cause.as_deref())
                .map(|cause| cut(cause, MAX_ITEM_CAUSE_CHARS)),
            device: data.device.clone(),
        })
    }
}

/// The work of one turn, named by the turn's id (its `chat.send` UUID).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct AgentWork {
    pub turn_id: String,
    #[cfg_attr(feature = "ts", ts(type = "number"))]
    pub started_at_ms: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional, type = "number"))]
    pub ended_at_ms: Option<u64>,
    pub items: Vec<WorkItem>,
    /// Tool steps that ended, the ones no longer listed included.
    pub tools: u32,
    /// What those tools used, each once, in order.
    pub subjects: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub subject_codes: Option<std::collections::BTreeMap<String, String>>,
    /// The Macs those tools used, each once, in order, as many as `subjects`.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    #[cfg_attr(
        feature = "ts",
        ts(as = "Option<Vec<crate::hub_devices::DeviceRef>>", optional)
    )]
    pub devices: Vec<crate::hub_devices::DeviceRef>,
}

impl AgentWork {
    pub fn new(turn_id: impl Into<String>, started_at_ms: u64) -> Self {
        Self {
            turn_id: turn_id.into(),
            started_at_ms,
            ended_at_ms: None,
            items: Vec::new(),
            tools: 0,
            subjects: Vec::new(),
            subject_codes: Default::default(),
            devices: Vec::new(),
        }
    }

    /// The step's latest state replaces its earlier one, in place. A turn
    /// has one plan, the latest the agent sent, whatever its id.
    pub fn record(&mut self, item: WorkItem) {
        let index = self.items.iter().position(|known| {
            known.id == item.id || (item.kind == WorkKind::Plan && known.kind == WorkKind::Plan)
        });
        let ended_before = index.is_some_and(|index| self.items[index].phase.ended());
        if item.kind == WorkKind::Tool {
            if item.phase.ended() && !ended_before {
                self.tools = self.tools.saturating_add(1);
            }
            if let Some(subject) = &item.subject
                && self.subjects.len() < MAX_WORK_SUBJECTS
                && !self.subjects.contains(subject)
            {
                self.subjects.push(subject.clone());
                if let Some(code) = &item.subject_code {
                    self.subject_codes
                        .get_or_insert_with(Default::default)
                        .insert(subject.clone(), code.clone());
                }
            }
            if let Some(device) = &item.device
                && self.devices.len() < MAX_WORK_SUBJECTS
                && self.devices.iter().all(|known| known.id != device.id)
            {
                self.devices.push(device.clone());
            }
        }
        match index {
            Some(index) => self.items[index] = item,
            None => self.items.push(item),
        }
        if self.items.len() > MAX_WORK_ITEMS {
            // The oldest step that ended leaves first; a running one stays in view.
            let oldest = self
                .items
                .iter()
                .position(|known| known.phase.ended())
                .unwrap_or(0);
            self.items.remove(oldest);
        }
    }

    /// The turn ended at `at_ms`; the first end is the one kept.
    pub fn end(&mut self, at_ms: u64) {
        if self.ended_at_ms.is_none() {
            self.ended_at_ms = Some(at_ms.max(self.started_at_ms));
        }
    }
}

/// What a turn did, as the hub keeps it with its answer (hub-v1, the
/// messages page): the folded line of an answer after later turns and when
/// the conversation is opened again. The steps themselves are live only.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct WorkSummary {
    #[cfg_attr(feature = "ts", ts(type = "number"))]
    pub started_at_ms: u64,
    #[cfg_attr(feature = "ts", ts(type = "number"))]
    pub ended_at_ms: u64,
    pub tools: u32,
    pub subjects: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub subject_codes: Option<std::collections::BTreeMap<String, String>>,
    /// The Macs the turn's tools used, as the hub kept them; absent from an
    /// older hub and from a turn that used none.
    #[serde(
        default,
        skip_serializing_if = "Vec::is_empty",
        deserialize_with = "crate::hub_devices::lenient_devices"
    )]
    #[cfg_attr(
        feature = "ts",
        ts(as = "Option<Vec<crate::hub_devices::DeviceRef>>", optional)
    )]
    pub devices: Vec<crate::hub_devices::DeviceRef>,
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tool(id: &str, phase: WorkPhase, subject: &str) -> WorkItem {
        WorkItem {
            id: id.into(),
            kind: WorkKind::Tool,
            phase,
            label: format!("Usando {subject}"),
            label_copy: None,
            subject_code: None,
            subject: Some(subject.into()),
            steps: Vec::new(),
            cause: None,
            device: None,
        }
    }

    #[test]
    fn catalogue_metadata_survives_the_wire_and_live_summary()
    -> Result<(), Box<dyn std::error::Error>> {
        let data: crate::wire::hub::ItemData = serde_json::from_value(serde_json::json!({
            "session_id": "s", "item_id": "t", "kind": "tool", "phase": "completed",
            "label": "Looking at Sample", "label_copy": {"code": "screenshot_app", "value": "Sample"},
            "subject": "the screen", "subject_code": "screen"
        }))?;
        let item = WorkItem::from_wire(&data).ok_or("expected a known work item")?;
        assert!(
            item.label.is_empty(),
            "known copy carries the label without duplicating it"
        );
        let copy = item.label_copy.as_ref().ok_or("expected activity copy")?;
        assert_eq!(copy.code, ActivityLabelCode::ScreenshotApp);
        assert_eq!(copy.value.as_deref(), Some("Sample"));
        let mut work = AgentWork::new("turn", 0);
        work.record(item);
        assert_eq!(
            work.subject_codes
                .as_ref()
                .and_then(|codes| codes.get("the screen"))
                .map(String::as_str),
            Some("screen")
        );
        let future: crate::wire::hub::ItemData = serde_json::from_value(serde_json::json!({
            "session_id": "s", "item_id": "future", "kind": "tool", "phase": "started",
            "label": "A future label in English", "label_copy": {"code": "future_code"}
        }))?;
        let future = WorkItem::from_wire(&future).ok_or("expected a future work item")?;
        assert_eq!(future.label, "A future label in English");
        assert!(future.label_copy.is_none());
        let old: WorkSummary = serde_json::from_value(serde_json::json!({
            "started_at_ms": 0, "ended_at_ms": 1, "tools": 1, "subjects": ["the screen"]
        }))?;
        assert!(old.subject_codes.is_none());
        Ok(())
    }

    #[test]
    fn a_step_is_replaced_in_place_and_a_tool_counts_once_when_it_ends() {
        let mut work = AgentWork::new("turno", 1_000);
        work.record(tool("a", WorkPhase::Started, "la pantalla"));
        work.record(tool("b", WorkPhase::Started, "el calendario"));
        work.record(tool("a", WorkPhase::Completed, "la pantalla"));
        work.record(tool("a", WorkPhase::Completed, "la pantalla"));
        assert_eq!(
            work.items.iter().map(|item| &item.id).collect::<Vec<_>>(),
            ["a", "b"]
        );
        assert_eq!(work.items[0].phase, WorkPhase::Completed);
        assert_eq!(work.tools, 1);
        assert_eq!(work.subjects, ["la pantalla", "el calendario"]);
    }

    #[test]
    fn past_the_ceiling_the_oldest_ended_step_leaves_and_stays_counted() {
        let mut work = AgentWork::new("turno", 0);
        work.record(tool("en-curso", WorkPhase::Started, "el Mac"));
        for index in 0..MAX_WORK_ITEMS {
            work.record(tool(&format!("t{index}"), WorkPhase::Completed, "el Mac"));
        }
        assert_eq!(work.items.len(), MAX_WORK_ITEMS);
        assert_eq!(work.items[0].id, "en-curso", "a running step stays listed");
        assert!(work.items.iter().all(|item| item.id != "t0"));
        assert_eq!(work.tools, MAX_WORK_ITEMS as u32);
    }

    #[test]
    fn the_first_end_is_kept_and_never_precedes_the_start() {
        let mut work = AgentWork::new("turno", 5_000);
        work.end(4_000);
        work.end(9_000);
        assert_eq!(work.ended_at_ms, Some(5_000));
    }

    #[test]
    fn a_wire_item_is_cut_to_the_ceilings_and_an_unknown_kind_is_left_out() {
        let data = crate::wire::hub::ItemData {
            session_id: "s".into(),
            item_id: "plan".into(),
            kind: "plan".into(),
            phase: "progress".into(),
            label: "ñ".repeat(MAX_ITEM_LABEL_CHARS + 5),
            label_copy: None,
            subject_code: None,
            subject: None,
            steps: Some(
                (0..MAX_PLAN_STEPS + 2)
                    .map(|index| crate::wire::hub::ItemStep {
                        text: format!("Paso {index}"),
                        status: "in_progress".into(),
                    })
                    .collect(),
            ),
            cause: None,
            cause_code: None,
            device: None,
        };
        let item = WorkItem::from_wire(&data);
        assert!(item.as_ref().is_some_and(|item| {
            item.label.chars().count() == MAX_ITEM_LABEL_CHARS
                && item.steps.len() == MAX_PLAN_STEPS
                && item.steps[0].status == WorkStepStatus::InProgress
        }));
        let future = crate::wire::hub::ItemData {
            kind: "browser".into(),
            ..data
        };
        assert_eq!(WorkItem::from_wire(&future), None);
    }

    /// What the assistant topic's ceiling counts on: a cut id, steps only
    /// in a plan, and one plan per turn.
    #[test]
    fn only_one_plan_has_steps_and_an_id_is_cut() {
        let step = || crate::wire::hub::ItemStep {
            text: "Paso".into(),
            status: "pending".into(),
        };
        let data = crate::wire::hub::ItemData {
            session_id: "s".into(),
            item_id: "x".repeat(MAX_ITEM_ID_CHARS + 5),
            kind: "tool".into(),
            phase: "started".into(),
            label: "Mirando la pantalla".into(),
            label_copy: None,
            subject_code: None,
            subject: None,
            steps: Some(vec![step()]),
            cause: None,
            cause_code: None,
            device: None,
        };
        let tool = WorkItem::from_wire(&data);
        assert!(tool.as_ref().is_some_and(|tool| {
            tool.steps.is_empty() && tool.id.chars().count() == MAX_ITEM_ID_CHARS
        }));
        let plan = |id: &str| crate::wire::hub::ItemData {
            item_id: id.into(),
            kind: "plan".into(),
            steps: Some(vec![step()]),
            ..data.clone()
        };
        let mut work = AgentWork::new("turno", 0);
        for id in ["plan-a", "plan-b"] {
            if let Some(item) = WorkItem::from_wire(&plan(id)) {
                work.record(item);
            }
        }
        assert_eq!(
            work.items
                .iter()
                .map(|item| item.id.as_str())
                .collect::<Vec<_>>(),
            ["plan-b"]
        );
    }

    #[test]
    fn subjects_stop_at_their_ceiling() {
        let mut work = AgentWork::new("turno", 0);
        for index in 0..MAX_WORK_SUBJECTS + 3 {
            work.record(tool(
                &format!("t{index}"),
                WorkPhase::Completed,
                &format!("s{index}"),
            ));
        }
        assert_eq!(work.subjects.len(), MAX_WORK_SUBJECTS);
        assert_eq!(work.tools, (MAX_WORK_SUBJECTS + 3) as u32);
    }
}
