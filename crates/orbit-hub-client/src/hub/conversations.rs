//! The conversations the Mac reads from the hub, a page at a time: the
//! list of them and the messages of one.
use super::*;

// Bound one surface in a history page to the hub's one-form budget. The
// enclosing page and its transport are bounded independently.
const MAX_UI_BYTES: usize = 16_384;
pub(super) const CHAT_UI_HEADER: &str = "x-orbit-chat-ui";

/// The size of one UI part discarded while admitting a history page.
#[derive(Debug)]
pub struct HubChatUiTooLarge {
    pub field: &'static str,
    pub bytes: u64,
    pub max_bytes: u64,
}
/// The hub's session ids are UUIDs; this is room for what `open_session`
/// accepts, no more.
use orbit_core::limits::MAX_SESSION_ID_BYTES;
use orbit_core::refusal::HubSessionField;

#[derive(Debug, thiserror::Error)]
#[error(
    "Session {position} of {rows} rows on the hub page: {field} is {bytes} bytes; allowed range is 1 to {max_bytes}"
)]
pub struct HubSessionInvalidRow {
    pub position: u64,
    pub rows: u64,
    pub field: HubSessionField,
    pub bytes: u64,
    pub max_bytes: u64,
}

#[derive(Debug, thiserror::Error)]
#[error("The cursor for the list of {rows} sessions does not match its last row")]
pub struct HubSessionsCursorMismatch {
    pub rows: u64,
}

/// One conversation as the hub lists it. The app writes its title,
/// the date, from `created_at_ms`.
#[derive(Debug, Deserialize)]
pub struct HubSession {
    pub id: String,
    /// The agent it is with; a hub without agents sends none.
    #[serde(default)]
    pub agent_id: Option<String>,
    pub created_at_ms: i64,
    pub last_at_ms: i64,
    pub message_count: u64,
}

#[derive(Deserialize)]
struct SessionsResponse {
    sessions: Vec<HubSession>,
    total: u64,
    next: Option<String>,
}

/// One page of the conversations the Mac lists, and how many the hub holds.
#[derive(Debug)]
pub struct HubSessions {
    /// Newest first, as many as the hub's page holds.
    pub sessions: Vec<HubSession>,
    /// Every conversation the hub holds for this Mac, listed or not.
    pub total: u64,
    /// The `before` of the next page; `None` on the last one.
    pub next: Option<String>,
}

/// Admits a page and refuses only a malformed one, with its numbers.
fn admit_sessions(payload: SessionsResponse) -> Result<HubSessions> {
    let rows = payload.sessions.len();
    for (index, session) in payload.sessions.iter().enumerate() {
        if session.id.is_empty() || session.id.len() > MAX_SESSION_ID_BYTES {
            return Err(HubSessionInvalidRow {
                position: index as u64 + 1,
                rows: rows as u64,
                field: HubSessionField::Id,
                bytes: session.id.len() as u64,
                max_bytes: MAX_SESSION_ID_BYTES as u64,
            }
            .into());
        }
    }
    if payload
        .next
        .as_ref()
        .is_some_and(|id| payload.sessions.last().is_none_or(|last| &last.id != id))
    {
        return Err(HubSessionsCursorMismatch { rows: rows as u64 }.into());
    }
    Ok(HubSessions {
        sessions: payload.sessions,
        total: payload.total,
        next: payload.next,
    })
}

/// One message of a conversation as the hub keeps it.
#[derive(Debug, Deserialize)]
pub struct HubMessage {
    pub id: i64,
    pub role: String,
    pub text: String,
    pub at_ms: Option<i64>,
    pub kind: String,
    #[serde(default)]
    pub duration_ms: Option<u64>,
    #[serde(default)]
    pub client_id: Option<String>,
    /// A voice note whose audio the hub keeps (`PUT /v1/voice-notes`).
    /// A hub up to 0.18.3 does not say it: its notes' audio is not there.
    #[serde(default)]
    pub audio_stored: bool,
    /// The files the message carried; absent from a 0.9.0 hub.
    #[serde(default)]
    pub attachments: Vec<orbit_core::attachments::Attachment>,
    /// What an answer's turn did; absent from a hub up to 0.11.
    #[serde(default)]
    pub work: Option<orbit_core::agent_work::WorkSummary>,
    #[serde(default)]
    pub ui: Option<orbit_core::GeneratedUi>,
    #[serde(default)]
    pub ui_action: Option<orbit_core::GeneratedUiAction>,
}

/// One page of a conversation: its messages in order, and the `before` of
/// the page of older ones.
#[derive(Debug, Deserialize)]
pub struct HubMessages {
    pub messages: Vec<HubMessage>,
    pub next: Option<i64>,
    /// Every message the conversation holds.
    pub total: u64,
    #[serde(default)]
    pub handed_over_from: Option<orbit_core::topics::SessionOrigin>,
    /// Produced locally while admitting this page.
    #[serde(skip)]
    pub discarded_ui: Vec<HubChatUiTooLarge>,
}

/// The hub refused a read with a status: its HTTP status and, when it said
/// one, the size and ceiling of what did not fit.
#[derive(Debug, thiserror::Error)]
#[error("The hub read returned HTTP {status}")]
pub struct HubReadStatus {
    pub status: u16,
    pub bytes: Option<u64>,
    pub max_bytes: Option<u64>,
}

#[derive(Debug, thiserror::Error)]
pub enum HubReadError {
    #[error(transparent)]
    Transport(#[from] TransportFailure),
    #[error(transparent)]
    Read(anyhow::Error),
}

impl From<reqwest::Error> for HubReadError {
    fn from(error: reqwest::Error) -> Self {
        Self::Transport(error.into())
    }
}

impl From<anyhow::Error> for HubReadError {
    fn from(error: anyhow::Error) -> Self {
        match error.downcast::<TransportFailure>() {
            Ok(failure) => Self::Transport(failure),
            Err(error) => Self::Read(error),
        }
    }
}

fn read_url(endpoint: &HubEndpoint, development: bool, path: &str) -> Result<reqwest::Url> {
    let base = parse_hub_url(
        endpoint.hub_url.as_deref().context("Hub missing")?,
        development,
    )?;
    Ok(base.join(path)?)
}

pub async fn sessions_page(
    endpoint: &HubEndpoint,
    token: &str,
    development: bool,
    before: Option<&str>,
    op: &Op,
) -> Result<HubSessions, HubReadError> {
    let mut url = read_url(endpoint, development, "v1/sessions")?;
    url.query_pairs_mut()
        .append_pair("before", before.unwrap_or(""));
    let body = hub_read(request(reqwest::Method::GET, url, Some(token), op)?).await?;
    Ok(admit_sessions(
        serde_json::from_value(body).map_err(anyhow::Error::from)?,
    )?)
}

/// One page of a conversation, the newest one without `before`.
pub async fn session_messages_page(
    endpoint: &HubEndpoint,
    token: &str,
    development: bool,
    session_id: &str,
    before: Option<i64>,
    op: &Op,
) -> Result<HubMessages, HubReadError> {
    let mut url = read_url(endpoint, development, "v1/sessions/")?;
    url.path_segments_mut()
        .map_err(|()| anyhow::anyhow!("Hub URL has no path"))?
        .pop_if_empty()
        .extend([session_id, "messages"]);
    if let Some(before) = before {
        url.query_pairs_mut()
            .append_pair("before", &before.to_string());
    }
    let request = request(reqwest::Method::GET, url, Some(token), op)?.header(CHAT_UI_HEADER, "1");
    let mut page: HubMessages =
        serde_json::from_value(hub_read(request).await?).map_err(anyhow::Error::from)?;
    for message in &mut page.messages {
        if let Some(ui) = message.ui.as_ref()
            && let Some(discarded) = oversized_chat_ui(ui)?
        {
            message.ui = None;
            page.discarded_ui.push(discarded);
        }
    }
    Ok(page)
}

fn oversized_chat_ui(ui: &orbit_core::GeneratedUi) -> Result<Option<HubChatUiTooLarge>> {
    let spec_bytes = serde_json::to_vec(&ui.spec)?.len();
    // The hub may derive fallback from the full-size spec after validation.
    // The wire part does not identify supplied and derived fallbacks.
    for (field, bytes) in [("spec", spec_bytes), ("fallback", ui.fallback.len())] {
        if bytes > MAX_UI_BYTES {
            return Ok(Some(HubChatUiTooLarge {
                field,
                bytes: bytes as u64,
                max_bytes: MAX_UI_BYTES as u64,
            }));
        }
    }
    Ok(None)
}

/// One bounded JSON read; a refusal keeps its status and, for a page that
/// does not fit, the hub's numbers.
async fn hub_read(request: reqwest::RequestBuilder) -> Result<Value, HubReadError> {
    let response = request.send().await?;
    let status = response.status();
    if !status.is_success() {
        let refusal = read_refusal(response, MAX_HUB_HTTP_BODY_BYTES)
            .await
            .unwrap_or_default();
        let number = |key: &str| refusal.numbers.get(key).copied();
        return Err(HubReadError::Read(
            HubReadStatus {
                status: status.as_u16(),
                bytes: number("bytes"),
                max_bytes: number("max_bytes"),
            }
            .into(),
        ));
    }
    Ok(bounded_json(response).await?)
}

#[cfg(test)]
mod session_list_tests {
    use super::*;

    #[test]
    fn a_page_is_admitted_with_its_rows_total_and_cursor() -> Result<()> {
        let admitted = admit_sessions(serde_json::from_value(json!({
            "sessions": [
                {"id": "session-b", "created_at_ms": 2, "last_at_ms": 9, "message_count": 4},
                {"id": "session-a", "created_at_ms": 1, "last_at_ms": 1, "message_count": 0},
            ],
            "total": 500,
            "next": "session-a",
        }))?)?;
        assert_eq!(admitted.sessions.len(), 2);
        assert_eq!(admitted.total, 500);
        assert_eq!(admitted.next.as_deref(), Some("session-a"));
        assert_eq!(admitted.sessions[0].last_at_ms, 9);
        Ok(())
    }

    #[test]
    fn a_malformed_conversation_is_refused_with_its_numbers() -> Result<()> {
        let payload = json!({"sessions": [
            {"id": "session-a", "created_at_ms": 3, "last_at_ms": 3, "message_count": 0},
            {"id": "", "created_at_ms": 2, "last_at_ms": 2, "message_count": 0},
        ], "total": 2, "next": null});
        let Err(error) = admit_sessions(serde_json::from_value(payload)?) else {
            bail!("an empty id was admitted");
        };
        assert_eq!(
            error.to_string(),
            "Session 2 of 2 rows on the hub page: id is 0 bytes; allowed range is 1 to 121"
        );
        Ok(())
    }

    #[test]
    fn a_cursor_that_is_not_the_last_row_is_refused() -> Result<()> {
        let payload = json!({"sessions": [
            {"id": "session-a", "created_at_ms": 3, "last_at_ms": 3, "message_count": 0},
        ], "total": 9, "next": "session-z"});
        let Err(error) = admit_sessions(serde_json::from_value(payload)?) else {
            bail!("a cursor past the page was admitted");
        };
        assert!(error.downcast_ref::<HubSessionsCursorMismatch>().is_some());
        Ok(())
    }
}
