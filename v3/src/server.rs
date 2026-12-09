//! `airport serve`: the chat as a local web page with voice input. Binds to 127.0.0.1 only; the
//! API key stays in this process and is only ever sent to the model service as a bearer token.
use std::collections::HashMap;
use std::io::Read;
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

use anyhow::{Context, Result};
use serde_json::{Value, json};
use tiny_http::{Header, Response, Server};

use crate::agent::{Agent, MAX_MESSAGE_CHARS, Session};
use crate::model::Ctx;

const PAGE: &str = include_str!("../web/index.html");
const TRANSCRIBE_URL: &str = "https://api.openai.com/v1/audio/transcriptions";
const TRANSCRIBE_MODEL: &str = "gpt-transcribe";
const MAX_AUDIO_BYTES: usize = 10 * 1024 * 1024; // about 10 minutes of Opus
const MAX_CHAT_BYTES: usize = 64 * 1024;
const MAX_SESSIONS: usize = 64;
const WORKERS: usize = 4; // a chat turn blocks its worker while the model answers
const NO_KEY: &str = "OPENAI_API_KEY is not set. Set it and restart `airport serve`, \
    or run `airport brief` for the offline answers.";

type Sessions = HashMap<String, (u64, Session)>;

pub struct State<'a> {
    pub ctx: &'a Ctx,
    pub agent: Option<Agent>,
    pub port: u16,
    /// Conversations by id with a last-used tick; the least recently used goes when the map is full.
    sessions: Mutex<(u64, Sessions)>,
}

#[derive(Debug)]
pub struct Reply {
    pub status: u16,
    pub content_type: &'static str,
    pub body: Vec<u8>,
}

fn json_reply(status: u16, body: Value) -> Reply {
    Reply { status, content_type: "application/json", body: body.to_string().into_bytes() }
}
fn error(status: u16, message: impl Into<String>) -> Reply {
    json_reply(status, json!({"error": message.into()}))
}

/// Browser recorders send WebM/Opus (Chrome, Firefox) or MP4/AAC (Safari); the transcription
/// service needs a filename with a matching extension. Returns (bare MIME type, extension).
fn audio_extension(content_type: &str) -> Option<(String, &'static str)> {
    let base = content_type.split(';').next().unwrap_or_default().trim().to_lowercase();
    let ext = match base.as_str() {
        "audio/webm" | "video/webm" => "webm",
        "audio/ogg" => "ogg",
        "audio/mp4" => "mp4",
        "audio/x-m4a" | "audio/m4a" => "m4a",
        "audio/mpeg" => "mp3",
        "audio/wav" | "audio/x-wav" => "wav",
        "audio/flac" => "flac",
        _ => return None,
    };
    Some((base, ext))
}

/// multipart/form-data body with the fields the transcription endpoint takes: model, response_format, file.
fn multipart_body(boundary: &str, filename: &str, mime: &str, audio: &[u8]) -> Vec<u8> {
    let field = |name: &str, value: &str| {
        format!("--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n")
    };
    let mut body = (field("model", TRANSCRIBE_MODEL) + &field("response_format", "json")).into_bytes();
    let file = format!(
        "--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n\
         Content-Type: {mime}\r\n\r\n"
    );
    body.extend_from_slice(file.as_bytes());
    body.extend_from_slice(audio);
    body.extend_from_slice(format!("\r\n--{boundary}--\r\n").as_bytes());
    body
}

fn nanos() -> u128 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or_default()
}

impl<'a> State<'a> {
    pub fn new(ctx: &'a Ctx, agent: Option<Agent>, port: u16) -> Self {
        State { ctx, agent, port, sessions: Mutex::new((0, HashMap::new())) }
    }

    /// The server spends the user's API key, so only this machine's own page may call it: the Host
    /// must be this server by its loopback name (stops DNS rebinding), and a POST that carries an
    /// Origin must come from this page (stops other websites posting here). `Some` = refused.
    pub fn refuse(&self, method: &str, host: &str, origin: Option<&str>) -> Option<Reply> {
        let ours = [format!("127.0.0.1:{}", self.port), format!("localhost:{}", self.port)];
        if !ours.iter().any(|name| name == host) {
            return Some(error(403, "this server only answers on its own 127.0.0.1 / localhost address"));
        }
        let foreign = |origin: &str| !ours.iter().any(|name| origin.strip_prefix("http://") == Some(name));
        (method == "POST" && origin.is_some_and(foreign)).then(|| error(403, "cross-site requests are refused"))
    }

    fn chat(&self, content_type: &str, body: &[u8]) -> Reply {
        // Requiring JSON keeps other websites from posting here: a cross-site JSON request needs
        // a CORS preflight, which this server never answers.
        if !content_type.to_lowercase().starts_with("application/json") {
            return error(415, "send JSON: {\"message\": \"...\", \"session_id\": \"...\"}");
        }
        if body.len() > MAX_CHAT_BYTES {
            return error(413, "the request is too large");
        }
        let Ok(request) = serde_json::from_slice::<Value>(body) else {
            return error(400, "the request body is not valid JSON");
        };
        let message = request["message"].as_str().unwrap_or_default().trim();
        if message.is_empty() {
            return error(400, "`message` must be a non-empty string");
        }
        if message.chars().count() > MAX_MESSAGE_CHARS {
            return error(400, format!("that message is too long (limit {MAX_MESSAGE_CHARS} characters)"));
        }
        let Some(agent) = &self.agent else { return error(503, NO_KEY) };
        let given = request["session_id"].as_str().filter(|id| !id.is_empty() && id.len() <= 64);
        let id = given.map(str::to_string).unwrap_or_else(|| format!("s{:x}", nanos()));
        // The session leaves the map for the turn, so the lock is not held while the model answers.
        let taken = self.sessions.lock().unwrap().1.remove(&id);
        let mut session = taken.map(|(_, session)| session).unwrap_or_default();
        let turn = session.turn(agent, self.ctx, message);
        let mut guard = self.sessions.lock().unwrap();
        let (tick, sessions) = &mut *guard;
        *tick += 1;
        if sessions.len() >= MAX_SESSIONS
            && let Some(oldest) = sessions.iter().min_by_key(|(_, (used, _))| *used).map(|(key, _)| key.clone())
        {
            sessions.remove(&oldest);
        }
        sessions.insert(id.clone(), (*tick, session));
        match turn {
            Ok(t) => json_reply(
                200,
                json!({"session_id": id, "answer": t.answer, "warnings": t.warnings, "tools": t.tools_called}),
            ),
            Err(e) => error(502, e.to_string()),
        }
    }

    fn transcribe(&self, content_type: &str, audio: &[u8]) -> Reply {
        let Some((mime, ext)) = audio_extension(content_type) else {
            return error(415, "Unsupported audio format; send WebM, Ogg, MP4, MP3 or WAV.");
        };
        if audio.is_empty() || audio.len() > MAX_AUDIO_BYTES {
            return error(413, "the recording must be between 1 byte and 10 MB");
        }
        let Some(agent) = &self.agent else { return error(503, NO_KEY) };
        let boundary = format!("airport-{:x}", nanos());
        let body = multipart_body(&boundary, &format!("speech.{ext}"), &mime, audio);
        let request = agent
            .http
            .post(TRANSCRIBE_URL)
            .bearer_auth(&agent.key)
            .header("Content-Type", format!("multipart/form-data; boundary={boundary}"))
            .body(body);
        match request.send() {
            Err(_) => error(502, "Speech-to-text is unavailable; please type instead."),
            Ok(r) if !r.status().is_success() => {
                eprintln!("  [transcribe] HTTP {}", r.status().as_u16());
                error(502, "Speech-to-text failed; please type instead.")
            }
            Ok(r) => {
                let reply: Value = r.json().unwrap_or(Value::Null);
                json_reply(200, json!({"text": reply["text"].as_str().unwrap_or_default().trim()}))
            }
        }
    }

    /// Route one request. Every failure is a JSON `{"error": ...}` with a matching status.
    pub fn handle(&self, method: &str, url: &str, content_type: &str, body: &[u8]) -> Reply {
        match (method, url.split('?').next().unwrap_or_default()) {
            ("GET", "/") => Reply { status: 200, content_type: "text/html; charset=utf-8", body: PAGE.into() },
            ("POST", "/api/chat") => self.chat(content_type, body),
            ("POST", "/api/transcribe") => self.transcribe(content_type, body),
            (_, "/" | "/api/chat" | "/api/transcribe") => error(405, "method not allowed"),
            _ => error(404, "not found"),
        }
    }
}

/// Serve until the process is stopped.
pub fn serve(ctx: &Ctx, args: &[String]) -> Result<()> {
    let port: u16 = match args {
        [] => 8080,
        [flag, value] if flag == "--port" => value.parse().context("--port takes a number, e.g. --port 8080")?,
        _ => anyhow::bail!("usage: airport serve [--port 8080]"),
    };
    let agent = Agent::from_env().map_err(|e| eprintln!("Note: {e}")).ok();
    let server = Server::http(("127.0.0.1", port)).map_err(|e| anyhow::anyhow!("cannot listen on port {port}: {e}"))?;
    println!("Airport investment agent: open http://127.0.0.1:{port} (Ctrl+C to stop)");
    let state = State::new(ctx, agent, port);
    std::thread::scope(|scope| {
        for _ in 0..WORKERS {
            scope.spawn(|| {
                while let Ok(mut request) = server.recv() {
                    let header = |name: &'static str| {
                        let found = request.headers().iter().find(|h| h.field.equiv(name));
                        found.map(|h| h.value.as_str().to_string()).unwrap_or_default()
                    };
                    let (method, url, content_type) =
                        (request.method().as_str().to_string(), request.url().to_string(), header("Content-Type"));
                    let (host, origin) = (header("Host"), Some(header("Origin")).filter(|o| !o.is_empty()));
                    let mut body = Vec::new();
                    let read = request.as_reader().take(MAX_AUDIO_BYTES as u64 + 1).read_to_end(&mut body);
                    let reply = match (state.refuse(&method, &host, origin.as_deref()), read) {
                        (Some(refused), _) => refused,
                        (None, Ok(_)) => state.handle(&method, &url, &content_type, &body),
                        (None, Err(_)) => error(400, "could not read the request body"),
                    };
                    let content_type = Header::from_bytes("Content-Type", reply.content_type).expect("static header");
                    let response = Response::from_data(reply.body).with_status_code(reply.status);
                    let _ = request.respond(response.with_header(content_type)); // the browser may have gone away
                }
            });
        }
    });
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn state() -> State<'static> {
        State::new(crate::data::test_ctx(), None, 8080)
    }
    fn error_of(reply: &Reply) -> String {
        assert_eq!(reply.content_type, "application/json");
        serde_json::from_slice::<Value>(&reply.body).unwrap()["error"].as_str().expect("an error").to_string()
    }

    #[test]
    fn serves_the_page_and_json_errors_for_unknown_routes() {
        let (state, page) = (state(), state().handle("GET", "/?x=1", "", b""));
        assert_eq!((page.status, page.content_type), (200, "text/html; charset=utf-8"));
        let html = String::from_utf8(page.body).unwrap();
        assert!(html.starts_with("<!doctype html>") && html.contains("/api/chat") && html.contains("/api/transcribe"));
        assert!(!html.contains("https://"), "the page must not load anything from the network");
        assert_eq!(state.handle("GET", "/nope", "", b"").status, 404);
        let wrong = state.handle("GET", "/api/chat", "", b"");
        assert_eq!((wrong.status, error_of(&wrong).as_str()), (405, "method not allowed"));
    }

    #[test]
    fn only_this_servers_own_host_and_origin_are_accepted() {
        let state = state();
        let status = |method, host, origin| state.refuse(method, host, origin).map(|reply| reply.status);
        for host in ["127.0.0.1:8080", "localhost:8080"] {
            assert_eq!(status("GET", host, None), None);
            assert_eq!(status("POST", host, None), None);
            assert_eq!(status("POST", host, Some("http://localhost:8080")), None);
            assert_eq!(status("POST", host, Some("http://127.0.0.1:8080")), None);
        }
        for host in ["evil.example:8080", "127.0.0.1", "localhost:9999", "127.0.0.1:8080.evil.example", ""] {
            assert_eq!(status("GET", host, None), Some(403), "{host}");
        }
        for origin in ["http://evil.example", "https://localhost:8080", "http://localhost:9999", "null"] {
            assert_eq!(status("POST", "127.0.0.1:8080", Some(origin)), Some(403), "{origin}");
        }
        assert!(error_of(&state.refuse("POST", "localhost:8080", Some("null")).unwrap()).contains("cross-site"));
    }

    #[test]
    fn chat_rejects_bad_requests_and_reports_a_missing_key() {
        let state = state();
        let post = |content_type: &str, body: &str| state.handle("POST", "/api/chat", content_type, body.as_bytes());
        assert_eq!(post("text/plain", "{\"message\": \"hi\"}").status, 415);
        assert_eq!(post("application/json", "not json").status, 400);
        assert!(error_of(&post("application/json", "{\"message\": \"  \"}")).contains("non-empty"));
        let long = json!({"message": "x".repeat(MAX_MESSAGE_CHARS + 1)}).to_string();
        assert!(error_of(&post("application/json", &long)).contains("too long"));
        assert_eq!(post("application/json", &"x".repeat(MAX_CHAT_BYTES + 1)).status, 413);
        let no_key = post("application/json; charset=utf-8", "{\"message\": \"Compare LA and Santa Ana\"}");
        assert_eq!(no_key.status, 503);
        assert!(error_of(&no_key).contains("OPENAI_API_KEY is not set"));
    }

    #[test]
    fn transcribe_checks_the_format_and_size_before_the_key() {
        let state = state();
        let post = |content_type: &str, body: &[u8]| state.handle("POST", "/api/transcribe", content_type, body);
        assert_eq!(post("text/plain", b"abc").status, 415);
        assert_eq!(post("audio/webm", b"").status, 413);
        assert_eq!(post("audio/webm", &vec![0; MAX_AUDIO_BYTES + 1]).status, 413);
        let no_key = post("audio/webm;codecs=opus", b"abc");
        assert_eq!((no_key.status, error_of(&no_key).contains("OPENAI_API_KEY")), (503, true));
    }

    #[test]
    fn audio_types_map_to_the_extension_the_service_expects() {
        let ext = |content_type: &str| audio_extension(content_type);
        assert_eq!(ext("audio/webm;codecs=opus"), Some(("audio/webm".to_string(), "webm")));
        assert_eq!(ext("Audio/MP4; codecs=mp4a.40.2"), Some(("audio/mp4".to_string(), "mp4")));
        assert_eq!(ext("audio/x-m4a").unwrap().1, "m4a");
        assert_eq!((ext("application/json"), ext("")), (None, None));
    }

    #[test]
    fn multipart_body_carries_the_model_and_the_audio_bytes() {
        let body = multipart_body("B", "speech.webm", "audio/webm", &[0, 159, 255]);
        let head = "--B\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\ngpt-transcribe\r\n\
                    --B\r\nContent-Disposition: form-data; name=\"response_format\"\r\n\r\njson\r\n\
                    --B\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech.webm\"\r\n\
                    Content-Type: audio/webm\r\n\r\n";
        assert_eq!(body, [head.as_bytes(), &[0, 159, 255], b"\r\n--B--\r\n"].concat());
    }
}
