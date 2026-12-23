//! A synthetic hub for a voice note's audio, on loopback only: `PUT` and
//! `GET /v1/voice-notes/{message_id}` as the contract of 0.18.4 says them,
//! and one page of a conversation's messages. Tests set how it answers and
//! read every request it received; it never reaches a real hub.
use anyhow::{Context, Result};
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    sync::{Arc, Mutex},
};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};

#[derive(Debug, Clone)]
pub(super) struct Received {
    pub(super) method: String,
    pub(super) path: String,
    pub(super) headers: BTreeMap<String, String>,
    pub(super) body: Vec<u8>,
}

/// How the hub answers a request.
#[derive(Clone)]
pub(super) enum Answer {
    /// As the contract says: a `PUT` keeps the audio, a `GET` returns it
    /// with its sha256, or `voice_note_unknown` when it has none.
    Contract,
    /// The hub's refusal envelope with this status and code.
    Refused(u16, &'static str),
    /// A hub without the routes (up to 0.18.3): FastAPI's own 404.
    WithoutRoute,
    /// The connection closes before any answer.
    Cut,
    /// The audio with another sha256 than its own.
    WrongSha256,
    /// A body that says it is this many bytes, and never sends them.
    Declared(u64),
}

pub(super) struct Hub {
    pub(super) received: Vec<Received>,
    pub(super) answer: Answer,
    /// What the hub keeps, by message id.
    pub(super) stored: BTreeMap<String, Vec<u8>>,
    /// `GET /v1/sessions/{id}/messages`: this page.
    pub(super) messages: Value,
    /// Each answer waits for one permit of this, once the request is read.
    pub(super) hold: Option<Arc<tokio::sync::Notify>>,
    /// One permit for each request read.
    pub(super) arrived: Arc<tokio::sync::Notify>,
}

pub(super) type Shared = Arc<Mutex<Hub>>;

pub(super) fn lock(hub: &Shared) -> std::sync::MutexGuard<'_, Hub> {
    hub.lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
}

/// The hub's URL and its shared state; it serves until the test ends.
pub(super) async fn start() -> Result<(String, Shared)> {
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
    let url = format!("http://{}", listener.local_addr()?);
    let hub = Arc::new(Mutex::new(Hub {
        received: Vec::new(),
        answer: Answer::Contract,
        stored: BTreeMap::new(),
        messages: json!({"messages": [], "next": null, "total": 0}),
        hold: None,
        arrived: Arc::new(tokio::sync::Notify::new()),
    }));
    let shared = hub.clone();
    tokio::spawn(async move {
        while let Ok((socket, _)) = listener.accept().await {
            let hub = shared.clone();
            tokio::spawn(async move {
                if let Err(error) = serve(socket, hub).await {
                    eprintln!("synthetic voice hub: {error:#}");
                }
            });
        }
    });
    Ok((url, hub))
}

/// The requests of `method` it received so far.
pub(super) fn requests(hub: &Shared, method: &str) -> Vec<Received> {
    lock(hub)
        .received
        .iter()
        .filter(|request| request.method == method)
        .cloned()
        .collect()
}

async fn read_request(socket: &mut BufReader<tokio::net::TcpStream>) -> Result<Received> {
    let mut line = String::new();
    socket.read_line(&mut line).await?;
    let mut words = line.split_whitespace();
    let method = words.next().context("no method")?.to_owned();
    let path = words.next().context("no path")?.to_owned();
    let mut headers = BTreeMap::new();
    loop {
        let mut line = String::new();
        socket.read_line(&mut line).await?;
        let line = line.trim_end();
        if line.is_empty() {
            break;
        }
        if let Some((name, value)) = line.split_once(':') {
            headers.insert(name.trim().to_ascii_lowercase(), value.trim().to_owned());
        }
    }
    let length = headers
        .get("content-length")
        .map_or(Ok(0), |value| value.parse::<usize>())?;
    let mut body = vec![0; length];
    socket.read_exact(&mut body).await?;
    Ok(Received {
        method,
        path,
        headers,
        body,
    })
}

async fn serve(socket: tokio::net::TcpStream, hub: Shared) -> Result<()> {
    let mut socket = BufReader::new(socket);
    let request = read_request(&mut socket).await?;
    let hold = {
        let mut hub = lock(&hub);
        hub.received.push(request.clone());
        hub.arrived.notify_one();
        hub.hold.clone()
    };
    if let Some(hold) = hold {
        hold.notified().await;
    }
    let answer = {
        let mut hub = lock(&hub);
        respond(&mut hub, &request)
    };
    if let Some(answer) = answer {
        socket.get_mut().write_all(&answer).await?;
    }
    socket.get_mut().shutdown().await?;
    Ok(())
}

fn wire(status: u16, headers: &[(&str, String)], body: &[u8]) -> Vec<u8> {
    let mut head = format!(
        "HTTP/1.1 {status} Synthetic\r\nContent-Length: {}\r\nConnection: close\r\n",
        body.len()
    );
    for (name, value) in headers {
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    head.push_str("\r\n");
    let mut bytes = head.into_bytes();
    bytes.extend_from_slice(body);
    bytes
}

fn envelope(status: u16, code: &str) -> Vec<u8> {
    let body = json!({"code": code, "message": "synthetic refusal",
        "refusal": {"code": code, "retry": {"kind": "never"}}})
    .to_string();
    wire(
        status,
        &[("Content-Type", "application/json".into())],
        body.as_bytes(),
    )
}

fn respond(hub: &mut Hub, request: &Received) -> Option<Vec<u8>> {
    if request.path.starts_with("/v1/sessions/") {
        let body = hub.messages.to_string();
        return Some(wire(
            200,
            &[("Content-Type", "application/json".into())],
            body.as_bytes(),
        ));
    }
    let id = request.path.strip_prefix("/v1/voice-notes/")?.to_owned();
    Some(match (hub.answer.clone(), request.method.as_str()) {
        (Answer::Cut, _) => return None,
        (Answer::WithoutRoute, _) => wire(
            404,
            &[("Content-Type", "application/json".into())],
            br#"{"detail":"Not Found"}"#,
        ),
        (Answer::Refused(status, code), _) => envelope(status, code),
        (Answer::Contract, "PUT") => {
            let sha256 = orbit_core::wire::sha256(&request.body);
            hub.stored.insert(id.clone(), request.body.clone());
            let body = json!({"message_id": id, "sha256": sha256, "stored": true}).to_string();
            wire(
                200,
                &[("Content-Type", "application/json".into())],
                body.as_bytes(),
            )
        }
        (Answer::Contract | Answer::WrongSha256, _) => match hub.stored.get(&id) {
            Some(wav) => {
                let sha256 = if matches!(hub.answer, Answer::WrongSha256) {
                    orbit_core::wire::sha256(b"other audio")
                } else {
                    orbit_core::wire::sha256(wav)
                };
                wire(
                    200,
                    &[
                        ("Content-Type", "audio/wav".into()),
                        ("x-orbit-sha256", sha256),
                    ],
                    wav,
                )
            }
            None => envelope(404, "voice_note_unknown"),
        },
        (Answer::Declared(bytes), _) => format!(
            "HTTP/1.1 200 Synthetic\r\nContent-Type: audio/wav\r\nContent-Length: {bytes}\r\nConnection: close\r\n\r\n"
        )
        .into_bytes(),
    })
}
