//! A voice turn's audio, transcribed by the hub (`POST
//! /v1/audio/transcribe`), with every failure named by its cause.
use super::*;
use orbit_core::VoiceTranscriptionFailure as Failure;

#[derive(Deserialize)]
struct SpeechResponse {
    text: String,
}

pub async fn transcribe(
    endpoint: &HubEndpoint,
    token: &str,
    development: bool,
    wav: Vec<u8>,
    op: &Op,
) -> std::result::Result<String, Failure> {
    let base = parse_hub_url(
        endpoint
            .hub_url
            .as_deref()
            .ok_or_else(|| failure("transcription_hub_not_configured", None))?,
        development,
    )
    .map_err(|_| failure("transcription_hub_invalid_url", None))?;
    let url = base
        .join("v1/audio/transcribe")
        .map_err(|_| failure("transcription_hub_invalid_url", None))?;
    let response = request(reqwest::Method::POST, url, Some(token), op)
        .map_err(|_| failure("transcription_hub_client_error", None))?
        .timeout(VOICE_HUB_HTTP_TIMEOUT)
        .header("Content-Type", "audio/wav")
        .body(wav)
        .send()
        .await
        .map_err(|error| {
            unanswered(TransportFailure::with_request_deadline(
                &error,
                VOICE_HUB_HTTP_TIMEOUT,
            ))
        })?;
    if !response.status().is_success() {
        return Err(refused(response).await);
    }
    let status = response.status().as_u16();
    let value: SpeechResponse = serde_json::from_value(
        json_body(response, MAX_HUB_HTTP_BODY_BYTES, VOICE_HUB_HTTP_TIMEOUT)
            .await
            .map_err(|error| invalid_response(error, status))?,
    )
    .map_err(|_| {
        let mut result = failure("transcription_hub_invalid_response", Some(status));
        result.attempts = Some(1);
        result
    })?;
    Ok(value.text)
}

/// A failure named by `code`, with the hub's status when it answered.
fn failure(code: &str, hub_status: Option<u16>) -> Failure {
    Failure {
        code: code.to_owned(),
        provider_status: None,
        hub_status,
        timeout_ms: None,
        bytes: None,
        max_bytes: None,
        attempts: None,
    }
}

/// An answer that does not read as one, or too large to read.
fn invalid_response(error: anyhow::Error, status: u16) -> Failure {
    if (200..300).contains(&status)
        && let Some(failure) = error.downcast_ref::<TransportFailure>()
    {
        return unanswered(*failure);
    }
    let mut result = failure("transcription_hub_invalid_response", Some(status));
    if let Some(size) = error.downcast_ref::<HubBodyTooLarge>() {
        result.code = "transcription_hub_response_too_large".into();
        result.bytes = Some(size.bytes);
        result.max_bytes = Some(size.max_bytes);
    }
    result.attempts = Some(1);
    result
}

/// The request got no answer: why, and which deadline fired.
fn unanswered(transport: TransportFailure) -> Failure {
    let (code, timeout_ms) = match transport {
        TransportFailure::ConnectionTimeout { .. }
        | TransportFailure::Connection
        | TransportFailure::Cut => ("hub_unreachable", None),
        TransportFailure::Timeout { deadline } => (
            "transcription_hub_timeout",
            Some(deadline.as_millis() as u64),
        ),
    };
    let mut result = failure(code, None);
    result.timeout_ms = timeout_ms;
    result.attempts = Some(1);
    result
}

/// The hub refused the audio: its code and numbers, as it said them.
async fn refused(response: reqwest::Response) -> Failure {
    let status = response.status().as_u16();
    let value = match read_refusal(response, MAX_HUB_HTTP_BODY_BYTES).await {
        Ok(value) => value,
        Err(error) => return invalid_response(error, status),
    };
    let code = value.details["code"]
        .as_str()
        .or(value.code.as_deref())
        .and_then(hub_code)
        .unwrap_or("transcription_hub_invalid_response");
    let number = |key: &str| value.numbers.get(key).copied();
    let mut result = failure(code, Some(status));
    result.provider_status = number("provider_status")
        .and_then(|number| u16::try_from(number).ok())
        .filter(|status| (100..=599).contains(status));
    result.timeout_ms = number("timeout_ms");
    result.bytes = number("bytes");
    result.max_bytes = number("max_bytes");
    result.attempts = number("attempts")
        .and_then(|number| u32::try_from(number).ok())
        .or(Some(1));
    result
}

#[cfg(test)]
mod voice_transport_tests {
    use super::*;

    #[tokio::test]
    async fn missing_and_invalid_hub_urls_have_distinct_causes() -> Result<()> {
        let missing = HubEndpoint::default();
        let invalid = HubEndpoint {
            hub_url: Some("not a hub URL".into()),
            ..HubEndpoint::default()
        };
        let Err(missing_failure) =
            transcribe(&missing, "synthetic", true, vec![0], &new_op()).await
        else {
            anyhow::bail!("missing hub URL unexpectedly transcribed voice")
        };
        let Err(invalid_failure) =
            transcribe(&invalid, "synthetic", true, vec![0], &new_op()).await
        else {
            anyhow::bail!("invalid hub URL unexpectedly transcribed voice")
        };
        assert_eq!(missing_failure.code, "transcription_hub_not_configured");
        assert_eq!(invalid_failure.code, "transcription_hub_invalid_url");
        Ok(())
    }

    #[tokio::test]
    async fn an_unreachable_hub_is_not_reported_as_unreachable_whisper() -> Result<()> {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
        let url = format!("http://{}", listener.local_addr()?);
        drop(listener);
        let endpoint = HubEndpoint {
            hub_url: Some(url),
            ..HubEndpoint::default()
        };
        let Err(failure) = transcribe(&endpoint, "synthetic", true, vec![0], &new_op()).await
        else {
            bail!("the closed loopback port unexpectedly accepted the request");
        };
        assert_eq!(failure.code, "hub_unreachable");
        assert_eq!(failure.attempts, Some(1));
        assert_eq!(failure.hub_status, None);
        assert_eq!(failure.timeout_ms, None);
        assert_eq!(failure.provider_status, None);
        Ok(())
    }
}
