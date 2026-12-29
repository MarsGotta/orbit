use crate::{DaemonConnection, EngineSnapshot, features::FeatureInput, topics::TopicCache};
use orbit_core::topics::{Knowledge, TopicData, TopicFrame, control};

/// The view says how many tools the engine offers, and carries neither their
/// names nor a retired frictionless or per-action approval field.
#[test]
fn projects_the_engine_without_its_catalogue_and_nothing_to_approve() {
    let mut topics = TopicCache::default();
    topics.observe_at(
        TopicFrame {
            epoch: "control-test".into(),
            revision: 1,
            data: TopicData::Control(Knowledge::Present {
                value: control::Value {
                    engine: Knowledge::Present {
                        value: control::Engine::Ready { tools: 2 },
                        as_of_ms: None,
                    },
                    retry_at_ms: None,
                    action: None,
                    history: Knowledge::Present {
                        value: control::History {
                            total: 0,
                            recent: Vec::new(),
                        },
                        as_of_ms: None,
                    },
                    folders: Box::new(Knowledge::Unknown {
                        why: orbit_core::topics::Pending::NotObservedYet,
                    }),
                },
                as_of_ms: None,
            }),
        },
        Some(1),
    );
    let local = crate::AppSnapshot::empty(1, DaemonConnection::Ready);
    let control = crate::features::control::project(&FeatureInput::new(&local, &topics))
        .expect("the control topic projects a view");
    assert_eq!(control.engine, EngineSnapshot::Ready { tools: 2 });
    let encoded = serde_json::to_value(&control).expect("control wire");
    for retired in [
        "engine_tools",
        "engine_tools_error",
        "frictionless",
        "frictionless_stopped_by_privacy",
        "approval_classes",
        "control_enabled",
    ] {
        assert!(
            encoded.get(retired).is_none(),
            "{retired} must not survive: {encoded}"
        );
    }
}
