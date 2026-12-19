use crate::config::Provider;
use crate::session::{Msg, Part};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::io::{BufRead, BufReader};
use std::sync::mpsc::{channel, RecvTimeoutError, Sender};
use std::time::Duration;

#[derive(Debug, Clone, PartialEq)]
pub enum Kind {
    Auth,
    Billing,
    RateLimit,
    Context,
    Server,
    Network,
    Bad,
    Stopped,
    Other,
}

#[derive(Debug, Clone)]
pub struct ApiError {
    pub kind: Kind,
    pub status: Option<u16>,
    pub body: String,
    pub retry_after: Option<u64>,
}

impl ApiError {
    fn new(kind: Kind, body: impl Into<String>) -> ApiError {
        ApiError { kind, status: None, body: body.into(), retry_after: None }
    }
}

pub struct Reply {
    pub parts: Vec<Part>,
    pub stop: String,
    pub tin: u64,
    pub tout: u64,
    pub sample: String,
}

pub enum Ev {
    Text(String),
    Thinking(String),
    Done(Result<Reply, ApiError>),
}

#[derive(Default, Clone, Debug)]
pub struct Limits {
    pub context: Option<u64>,
    pub max_out: Option<u64>,
}

pub fn explain(e: &ApiError) -> String {
    let head = match e.kind {
        Kind::Auth => "The provider rejected the API key: it is missing, wrong, or not allowed to use this model. Check it with /setup.",
        Kind::Billing => "The provider says the account has no credit left or its quota is used up. Add credit with the provider, or switch with /provider. The app cannot fix this itself.",
        Kind::RateLimit => "The provider is limiting how fast requests can be sent.",
        Kind::Context => "The conversation is longer than the model can read.",
        Kind::Server => "The provider had a problem on its side. This is not caused by your settings.",
        Kind::Network => "The app could not reach the provider: a network problem, a wrong address, or the service is down.",
        Kind::Bad => "The provider refused the request as invalid, for example an unknown model name or an option it does not support.",
        Kind::Stopped => "Stopped by you.",
        Kind::Other => "The provider returned an unexpected error.",
    };
    let status = e.status.map(|s| format!(" (HTTP {})", s)).unwrap_or_default();
    if e.body.trim().is_empty() {
        format!("{}{}", head, status)
    } else {
        format!(
            "{}{}\nThe provider said: {}",
            head,
            status,
            crate::util::clip(e.body.trim(), 1500)
        )
    }
}

fn classify(status: u16, body: String, retry_after: Option<u64>) -> ApiError {
    let b = body.to_lowercase();
    let kind = if status == 401 || status == 403 {
        Kind::Auth
    } else if status == 402
        || b.contains("insufficient_quota")
        || b.contains("credit balance")
        || b.contains("billing")
    {
        Kind::Billing
    } else if status == 413
        || b.contains("context_length")
        || b.contains("context length")
        || b.contains("context window")
        || b.contains("prompt is too long")
        || b.contains("too many tokens")
        || b.contains("maximum context")
    {
        Kind::Context
    } else if status == 429 {
        Kind::RateLimit
    } else if status >= 500 {
        Kind::Server
    } else if matches!(status, 400 | 404 | 422) {
        Kind::Bad
    } else {
        Kind::Other
    };
    ApiError { kind, status: Some(status), body, retry_after }
}

fn base(p: &Provider) -> String {
    p.base_url.trim_end_matches('/').to_string()
}

fn versioned(p: &Provider, tail: &str) -> String {
    let b = base(p);
    if b.ends_with("/v1") {
        format!("{}/{}", b, tail)
    } else {
        format!("{}/v1/{}", b, tail)
    }
}

fn chat_url(p: &Provider) -> String {
    if p.kind == "anthropic" {
        versioned(p, "messages")
    } else {
        format!("{}/chat/completions", base(p))
    }
}

fn models_url(p: &Provider) -> String {
    if p.kind == "anthropic" {
        versioned(p, "models")
    } else {
        format!("{}/models", base(p))
    }
}

fn prepare(p: &Provider, req: ureq::Request) -> ureq::Request {
    let mut req = req;
    if p.kind == "anthropic" {
        req = req.set("anthropic-version", "2023-06-01");
    }
    let key = p.key();
    if key.is_empty() {
        return req;
    }
    if p.auth == "bearer" {
        req.set("authorization", &format!("Bearer {}", key))
    } else if p.kind == "anthropic" {
        req.set("x-api-key", &key)
    } else {
        req.set("api-key", &key)
    }
}

fn agent(read_secs: u64) -> ureq::Agent {
    ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(30))
        .timeout_read(Duration::from_secs(read_secs))
        .try_proxy_from_env(true)
        .build()
}

fn finish(res: Result<ureq::Response, ureq::Error>) -> Result<ureq::Response, ApiError> {
    match res {
        Ok(r) => Ok(r),
        Err(ureq::Error::Status(code, resp)) => {
            let retry = resp.header("retry-after").and_then(|v| v.trim().parse::<u64>().ok());
            let body = resp.into_string().unwrap_or_default();
            Err(classify(code, body, retry))
        }
        Err(ureq::Error::Transport(t)) => Err(ApiError::new(Kind::Network, t.to_string())),
    }
}

fn post(p: &Provider, url: &str, body: &Value) -> Result<ureq::Response, ApiError> {
    let req = prepare(p, agent(300).post(url).set("content-type", "application/json"));
    finish(req.send_json(body.clone()))
}

fn get_json(p: &Provider, url: &str) -> Result<Value, ApiError> {
    let resp = finish(prepare(p, agent(20).get(url)).call())?;
    resp.into_json::<Value>()
        .map_err(|e| ApiError::new(Kind::Other, format!("The answer was not valid JSON: {}", e)))
}

pub fn list_models(p: &Provider) -> Result<Vec<String>, ApiError> {
    let url = if p.kind == "anthropic" {
        format!("{}?limit=1000", models_url(p))
    } else {
        models_url(p)
    };
    let v = get_json(p, &url)?;
    let mut out: Vec<String> = v["data"]
        .as_array()
        .map(|a| a.iter().filter_map(|m| m["id"].as_str().map(String::from)).collect())
        .unwrap_or_default();
    if crate::config::is_gemini(&p.base_url) {
        out = out
            .into_iter()
            .map(|m| m.strip_prefix("models/").map(String::from).unwrap_or(m))
            .filter(|m| (m.starts_with("gemini") || m.starts_with("gemma")) && !["embedding", "aqa", "imagen", "veo", "tts"].iter().any(|x| m.contains(x)))
            .collect();
    }
    out.sort();
    out.dedup();
    Ok(out)
}

pub fn limits(p: &Provider) -> Limits {
    let url = format!("{}/{}", models_url(p), p.model);
    let v = match get_json(p, &url) {
        Ok(v) => v,
        Err(_) => return Limits::default(),
    };
    let pick = |keys: &[&str]| keys.iter().find_map(|k| v[*k].as_u64());
    Limits {
        context: pick(&["max_input_tokens", "context_length", "context_window", "max_model_len"]),
        max_out: pick(&["max_tokens", "max_completion_tokens"]),
    }
}

fn text_of(parts: &[Part]) -> String {
    parts
        .iter()
        .filter_map(|p| match p {
            Part::Text { text } => Some(text.as_str()),
            _ => None,
        })
        .collect::<Vec<_>>()
        .join("\n")
}

fn image_url_part(p: &Part) -> Option<Value> {
    if let Part::Image { name, media_type, file } = p {
        return Some(match crate::attach::image_data(file) {
            Some(data) => json!({"type": "image_url", "image_url": {"url": format!("data:{};base64,{}", media_type, data)}}),
            None => json!({"type": "text", "text": format!("[The attached image {} is no longer available.]", name)}),
        });
    }
    None
}

fn openai_messages(system: &str, msgs: &[Msg]) -> Vec<Value> {
    let mut out = vec![json!({"role": "system", "content": system})];
    for m in msgs {
        if m.role == "assistant" {
            let text = text_of(&m.parts);
            let calls: Vec<Value> = m
                .parts
                .iter()
                .filter_map(|p| match p {
                    Part::ToolUse { id, name, input, extra } => {
                        let mut call = json!({
                            "id": id,
                            "type": "function",
                            "function": {"name": name, "arguments": input.to_string()}
                        });
                        if let Some(x) = extra {
                            call["extra_content"] = x.clone();
                        }
                        Some(call)
                    }
                    _ => None,
                })
                .collect();
            let mut v = json!({"role": "assistant", "content": if text.is_empty() { Value::Null } else { json!(text) }});
            if !calls.is_empty() {
                v["tool_calls"] = json!(calls);
            }
            out.push(v);
        } else {
            for p in &m.parts {
                if let Part::ToolResult { id, content, .. } = p {
                    out.push(json!({"role": "tool", "tool_call_id": id, "content": content}));
                }
            }
            let text = text_of(&m.parts);
            let images: Vec<Value> = m.parts.iter().filter_map(image_url_part).collect();
            if !images.is_empty() {
                let mut content = vec![json!({"type": "text", "text": if text.is_empty() { "(attached)".to_string() } else { text }})];
                content.extend(images);
                out.push(json!({"role": "user", "content": content}));
            } else if !text.is_empty() {
                out.push(json!({"role": "user", "content": text}));
            }
        }
    }
    out
}

fn anthropic_messages(msgs: &[Msg]) -> Vec<Value> {
    msgs.iter()
        .map(|m| {
            let mut blocks: Vec<Value> = vec![];
            for p in &m.parts {
                if let Part::ToolResult { id, content, is_error } = p {
                    blocks.push(json!({"type": "tool_result", "tool_use_id": id, "content": content, "is_error": is_error}));
                }
            }
            for p in &m.parts {
                match p {
                    Part::Text { text } if !text.is_empty() => {
                        blocks.push(json!({"type": "text", "text": text}))
                    }
                    Part::ToolUse { id, name, input, .. } => {
                        blocks.push(json!({"type": "tool_use", "id": id, "name": name, "input": input}))
                    }
                    Part::Image { name, media_type, file } => blocks.push(match crate::attach::image_data(file) {
                        Some(data) => json!({"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}),
                        None => json!({"type": "text", "text": format!("[The attached image {} is no longer available.]", name)}),
                    }),
                    _ => {}
                }
            }
            json!({"role": m.role, "content": blocks})
        })
        .collect()
}

fn parse_args(raw: &str) -> Value {
    if raw.trim().is_empty() {
        return json!({});
    }
    serde_json::from_str(raw).unwrap_or_else(|_| json!({"__invalid_arguments": raw}))
}

fn io_error(e: std::io::Error) -> ApiError {
    ApiError::new(Kind::Network, format!("The connection broke while the answer was arriving: {}", e))
}

fn gone() -> ApiError {
    ApiError::new(Kind::Stopped, "")
}

fn openai_chat(
    p: &Provider,
    system: &str,
    msgs: &[Msg],
    tools: &[Value],
    max_out: Option<u64>,
    tx: &Sender<Ev>,
) -> Result<Reply, ApiError> {
    let mut body = json!({
        "model": p.model,
        "messages": openai_messages(system, msgs),
        "stream": true,
        "stream_options": {"include_usage": true}
    });
    if !tools.is_empty() {
        body["tools"] = json!(tools
            .iter()
            .map(|t| {
                let mut f = json!({"name": t["name"], "description": t["description"]});
                let empty = t["input_schema"]["properties"].as_object().map(|o| o.is_empty()).unwrap_or(true);
                if !empty {
                    f["parameters"] = t["input_schema"].clone();
                }
                json!({"type": "function", "function": f})
            })
            .collect::<Vec<_>>());
    }
    if let Some(m) = max_out {
        body["max_tokens"] = json!(m);
    }
    let url = chat_url(p);
    let mut attempt = post(p, &url, &body);
    for _ in 0..2 {
        match &attempt {
            Err(e) if e.kind == Kind::Bad && e.body.contains("stream_options") => {
                body.as_object_mut().map(|o| o.remove("stream_options"));
            }
            Err(e) if e.kind == Kind::Bad && e.body.contains("max_completion_tokens") && body.get("max_tokens").is_some() => {
                if let Some(o) = body.as_object_mut() {
                    if let Some(m) = o.remove("max_tokens") {
                        o.insert("max_completion_tokens".into(), m);
                    }
                }
            }
            _ => break,
        }
        attempt = post(p, &url, &body);
    }
    let resp = attempt?;
    if !resp.content_type().contains("event-stream") {
        let v: Value = resp
            .into_json()
            .map_err(|e| ApiError::new(Kind::Other, format!("The answer was not valid JSON: {}", e)))?;
        return openai_full(&v, tx);
    }
    let mut rd = BufReader::new(resp.into_reader());
    let mut buf: Vec<u8> = Vec::new();
    let mut text = String::new();
    let mut calls: BTreeMap<u64, (String, String, String, Option<Value>)> = BTreeMap::new();
    let (mut stop, mut tin, mut tout) = (String::new(), 0u64, 0u64);
    let mut sample = String::new();
    loop {
        buf.clear();
        match rd.read_until(b'\n', &mut buf) {
            Ok(0) => break,
            Ok(_) => {}
            Err(e) => return Err(io_error(e)),
        }
        let line = String::from_utf8_lossy(&buf).trim().to_string();
        if sample.len() < 1500 && !line.is_empty() {
            sample.push_str(&line);
            sample.push('\n');
        }
        let Some(data) = line.strip_prefix("data:") else { continue };
        let data = data.trim();
        if data == "[DONE]" {
            break;
        }
        let Ok(v) = serde_json::from_str::<Value>(data) else { continue };
        if v.get("error").is_some() {
            return Err(classify(v["error"]["code"].as_u64().unwrap_or(500) as u16, data.to_string(), None));
        }
        if let Some(u) = v["usage"].as_object() {
            tin = u.get("prompt_tokens").and_then(|x| x.as_u64()).unwrap_or(tin);
            tout = u.get("completion_tokens").and_then(|x| x.as_u64()).unwrap_or(tout);
        }
        let choice = &v["choices"][0];
        if let Some(r) = choice["finish_reason"].as_str() {
            stop = r.to_string();
        }
        let delta = &choice["delta"];
        if let Some(t) = delta["content"].as_str() {
            if !t.is_empty() {
                text.push_str(t);
                tx.send(Ev::Text(t.to_string())).map_err(|_| gone())?;
            }
        }
        for key in ["reasoning_content", "reasoning"] {
            if let Some(t) = delta[key].as_str() {
                if !t.is_empty() {
                    tx.send(Ev::Thinking(t.to_string())).map_err(|_| gone())?;
                }
            }
        }
        if let Some(arr) = delta["tool_calls"].as_array() {
            for tc in arr {
                let named = tc["function"]["name"].as_str().map(|n| !n.is_empty()).unwrap_or(false);
                let has_id = tc["id"].as_str().map(|n| !n.is_empty()).unwrap_or(false);
                let idx = match tc["index"].as_u64() {
                    Some(i) => i,
                    None if named || has_id => calls.keys().next_back().map(|k| k + 1).unwrap_or(0),
                    None => calls.keys().next_back().copied().unwrap_or(0),
                };
                let entry = calls.entry(idx).or_default();
                if let Some(id) = tc["id"].as_str() {
                    if !id.is_empty() {
                        entry.0 = id.to_string();
                    }
                }
                if let Some(x) = tc.get("extra_content") {
                    if !x.is_null() {
                        entry.3 = Some(x.clone());
                    }
                }
                if let Some(n) = tc["function"]["name"].as_str() {
                    entry.1.push_str(n);
                }
                if let Some(a) = tc["function"]["arguments"].as_str() {
                    entry.2.push_str(a);
                }
            }
        }
    }
    let mut parts = vec![];
    if !text.is_empty() {
        parts.push(Part::Text { text });
    }
    for (i, (id, name, args, extra)) in calls {
        let id = if id.is_empty() { format!("call_{}", i) } else { id };
        parts.push(Part::ToolUse { id, name, input: parse_args(&args), extra });
    }
    Ok(Reply { parts, stop, tin, tout, sample })
}

fn openai_full(v: &Value, tx: &Sender<Ev>) -> Result<Reply, ApiError> {
    let msg = &v["choices"][0]["message"];
    let mut parts = vec![];
    if let Some(t) = msg["content"].as_str() {
        if !t.is_empty() {
            tx.send(Ev::Text(t.to_string())).map_err(|_| gone())?;
            parts.push(Part::Text { text: t.to_string() });
        }
    }
    if let Some(arr) = msg["tool_calls"].as_array() {
        for (i, tc) in arr.iter().enumerate() {
            parts.push(Part::ToolUse {
                id: tc["id"].as_str().map(String::from).unwrap_or(format!("call_{}", i)),
                name: tc["function"]["name"].as_str().unwrap_or("").to_string(),
                input: parse_args(tc["function"]["arguments"].as_str().unwrap_or("")),
                extra: tc.get("extra_content").filter(|x| !x.is_null()).cloned(),
            });
        }
    }
    Ok(Reply {
        parts,
        stop: v["choices"][0]["finish_reason"].as_str().unwrap_or("").to_string(),
        tin: v["usage"]["prompt_tokens"].as_u64().unwrap_or(0),
        tout: v["usage"]["completion_tokens"].as_u64().unwrap_or(0),
        sample: v.to_string().chars().take(1500).collect(),
    })
}

fn anthropic_chat(
    p: &Provider,
    system: &str,
    msgs: &[Msg],
    tools: &[Value],
    max_out: Option<u64>,
    tx: &Sender<Ev>,
) -> Result<Reply, ApiError> {
    let mut body = json!({
        "model": p.model,
        "max_tokens": max_out.unwrap_or(32000),
        "system": system,
        "messages": anthropic_messages(msgs),
        "stream": true
    });
    if !tools.is_empty() {
        body["tools"] = json!(tools);
    }
    let resp = post(p, &chat_url(p), &body)?;
    if !resp.content_type().contains("event-stream") {
        let v: Value = resp
            .into_json()
            .map_err(|e| ApiError::new(Kind::Other, format!("The answer was not valid JSON: {}", e)))?;
        return anthropic_full(&v, tx);
    }
    let mut rd = BufReader::new(resp.into_reader());
    let mut buf: Vec<u8> = Vec::new();
    // index -> (is_tool, id, name, accumulated text or json)
    let mut blocks: BTreeMap<u64, (bool, String, String, String)> = BTreeMap::new();
    let (mut stop, mut tin, mut tout) = (String::new(), 0u64, 0u64);
    loop {
        buf.clear();
        match rd.read_until(b'\n', &mut buf) {
            Ok(0) => break,
            Ok(_) => {}
            Err(e) => return Err(io_error(e)),
        }
        let line = String::from_utf8_lossy(&buf).trim().to_string();
        let Some(data) = line.strip_prefix("data:") else { continue };
        let Ok(v) = serde_json::from_str::<Value>(data.trim()) else { continue };
        match v["type"].as_str().unwrap_or("") {
            "message_start" => {
                let u = &v["message"]["usage"];
                tin = ["input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"]
                    .iter()
                    .map(|k| u[*k].as_u64().unwrap_or(0))
                    .sum();
                tout = u["output_tokens"].as_u64().unwrap_or(0);
            }
            "content_block_start" => {
                let idx = v["index"].as_u64().unwrap_or(0);
                let cb = &v["content_block"];
                if cb["type"] == "tool_use" {
                    blocks.insert(
                        idx,
                        (
                            true,
                            cb["id"].as_str().unwrap_or("").to_string(),
                            cb["name"].as_str().unwrap_or("").to_string(),
                            String::new(),
                        ),
                    );
                } else {
                    blocks.insert(idx, (false, String::new(), String::new(), String::new()));
                }
            }
            "content_block_delta" => {
                let idx = v["index"].as_u64().unwrap_or(0);
                let d = &v["delta"];
                match d["type"].as_str().unwrap_or("") {
                    "text_delta" => {
                        let t = d["text"].as_str().unwrap_or("");
                        blocks.entry(idx).or_default().3.push_str(t);
                        tx.send(Ev::Text(t.to_string())).map_err(|_| gone())?;
                    }
                    "input_json_delta" => {
                        blocks.entry(idx).or_default().3.push_str(d["partial_json"].as_str().unwrap_or(""));
                    }
                    "thinking_delta" => {
                        let t = d["thinking"].as_str().unwrap_or("");
                        tx.send(Ev::Thinking(t.to_string())).map_err(|_| gone())?;
                    }
                    _ => {}
                }
            }
            "message_delta" => {
                if let Some(r) = v["delta"]["stop_reason"].as_str() {
                    stop = r.to_string();
                }
                if let Some(o) = v["usage"]["output_tokens"].as_u64() {
                    tout = o;
                }
            }
            "error" => {
                let kind = match v["error"]["type"].as_str().unwrap_or("") {
                    "overloaded_error" | "api_error" => Kind::Server,
                    "rate_limit_error" => Kind::RateLimit,
                    "authentication_error" | "permission_error" => Kind::Auth,
                    "invalid_request_error" => Kind::Bad,
                    _ => Kind::Other,
                };
                return Err(ApiError { kind, status: None, body: data.trim().to_string(), retry_after: None });
            }
            _ => {}
        }
    }
    let mut parts = vec![];
    for (_, (is_tool, id, name, acc)) in blocks {
        if is_tool {
            parts.push(Part::ToolUse { id, name, input: parse_args(&acc), extra: None });
        } else if !acc.is_empty() {
            parts.push(Part::Text { text: acc });
        }
    }
    Ok(Reply { parts, stop, tin, tout, sample: String::new() })
}

fn anthropic_full(v: &Value, tx: &Sender<Ev>) -> Result<Reply, ApiError> {
    let mut parts = vec![];
    for b in v["content"].as_array().cloned().unwrap_or_default() {
        match b["type"].as_str().unwrap_or("") {
            "text" => {
                let t = b["text"].as_str().unwrap_or("").to_string();
                if !t.is_empty() {
                    tx.send(Ev::Text(t.clone())).map_err(|_| gone())?;
                    parts.push(Part::Text { text: t });
                }
            }
            "tool_use" => parts.push(Part::ToolUse {
                id: b["id"].as_str().unwrap_or("").to_string(),
                name: b["name"].as_str().unwrap_or("").to_string(),
                input: b["input"].clone(),
                extra: None,
            }),
            _ => {}
        }
    }
    Ok(Reply {
        parts,
        stop: v["stop_reason"].as_str().unwrap_or("").to_string(),
        tin: v["usage"]["input_tokens"].as_u64().unwrap_or(0),
        tout: v["usage"]["output_tokens"].as_u64().unwrap_or(0),
        sample: String::new(),
    })
}

fn chat_inner(
    p: &Provider,
    system: &str,
    msgs: &[Msg],
    tools: &[Value],
    max_out: Option<u64>,
    tx: &Sender<Ev>,
) -> Result<Reply, ApiError> {
    if p.kind == "anthropic" {
        anthropic_chat(p, system, msgs, tools, max_out, tx)
    } else {
        openai_chat(p, system, msgs, tools, max_out, tx)
    }
}

fn chat(
    p: &Provider,
    system: &str,
    msgs: &[Msg],
    tools: &[Value],
    max_out: Option<u64>,
    tx: &Sender<Ev>,
) -> Result<Reply, ApiError> {
    let started = std::time::Instant::now();
    crate::util::diag(&format!("request {} model={} messages={} tools={}", chat_url(p), p.model, msgs.len(), tools.len()));
    let result = chat_inner(p, system, msgs, tools, max_out, tx);
    let ms = started.elapsed().as_millis();
    match &result {
        Ok(r) => {
            let text_chars: usize = r.parts.iter().map(|x| if let Part::Text { text } = x { text.len() } else { 0 }).sum();
            let calls: Vec<String> = r.parts.iter().filter_map(|x| if let Part::ToolUse { name, .. } = x { Some(name.clone()) } else { None }).collect();
            let mut line = format!("reply ok in {}ms: finish={:?} text_chars={} tool_calls={:?} tokens_in={} tokens_out={}", ms, r.stop, text_chars, calls, r.tin, r.tout);
            if r.parts.is_empty() {
                line.push_str(&format!(" EMPTY REPLY, raw start: {}", r.sample));
            }
            crate::util::diag(&line);
        }
        Err(e) => crate::util::diag(&format!("reply error in {}ms: kind={:?} http={:?} body={}", ms, e.kind, e.status, crate::util::clip(&e.body, 2000))),
    }
    result
}

pub fn call(
    p: &Provider,
    system: &str,
    msgs: &[Msg],
    tools: &[Value],
    max_out: Option<u64>,
    mut on_event: impl FnMut(&Ev),
) -> Result<Reply, ApiError> {
    let (tx, rx) = channel();
    let (p2, s2, m2, t2) = (p.clone(), system.to_string(), msgs.to_vec(), tools.to_vec());
    std::thread::spawn(move || {
        let r = chat(&p2, &s2, &m2, &t2, max_out, &tx);
        let _ = tx.send(Ev::Done(r));
    });
    loop {
        if crate::util::stopped() {
            return Err(gone());
        }
        match rx.recv_timeout(Duration::from_millis(100)) {
            Ok(Ev::Done(r)) => return r,
            Ok(ev) => on_event(&ev),
            Err(RecvTimeoutError::Timeout) => {}
            Err(RecvTimeoutError::Disconnected) => {
                return Err(ApiError::new(Kind::Other, "The request ended without an answer."))
            }
        }
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn pictures_are_sent_in_each_providers_own_shape() {
        let dir = std::env::temp_dir().join(format!("agent-img-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let f = dir.join("p.png");
        std::fs::write(&f, b"foo").unwrap();
        let msg = Msg {
            role: "user".into(),
            parts: vec![
                Part::Text { text: "look".into() },
                Part::Image { name: "p.png".into(), media_type: "image/png".into(), file: f.to_string_lossy().to_string() },
                Part::Image { name: "gone.png".into(), media_type: "image/png".into(), file: "/nonexistent/x.png".into() },
            ],
        };
        let o = openai_messages("sys", &[msg.clone()]);
        let c = o[1]["content"].as_array().unwrap();
        assert_eq!(c[0]["text"], "look");
        assert_eq!(c[1]["image_url"]["url"], "data:image/png;base64,Zm9v");
        assert!(c[2]["text"].as_str().unwrap().contains("no longer available"));
        let a = anthropic_messages(&[msg]);
        let b = a[0]["content"].as_array().unwrap();
        assert_eq!(b[1]["source"]["data"], "Zm9v");
        assert_eq!(b[1]["source"]["media_type"], "image/png");
        assert_eq!(b[1]["type"], "image");
        let _ = std::fs::remove_dir_all(&dir);
    }

    use super::*;

    #[test]
    fn classifies_errors() {
        assert_eq!(classify(401, "bad key".into(), None).kind, Kind::Auth);
        assert_eq!(classify(401, "invalid key, see your billing page".into(), None).kind, Kind::Auth);
        assert_eq!(classify(403, "check your billing and quota".into(), None).kind, Kind::Auth);
        assert_eq!(classify(429, "slow down".into(), None).kind, Kind::RateLimit);
        assert_eq!(classify(429, "insufficient_quota".into(), None).kind, Kind::Billing);
        assert_eq!(classify(400, "prompt is too long".into(), None).kind, Kind::Context);
        assert_eq!(classify(503, "".into(), None).kind, Kind::Server);
        assert_eq!(classify(402, "".into(), None).kind, Kind::Billing);
    }

    #[test]
    fn explanation_has_no_placeholders() {
        for k in [Kind::Auth, Kind::Billing, Kind::RateLimit, Kind::Context, Kind::Server, Kind::Network, Kind::Bad, Kind::Stopped, Kind::Other] {
            let text = explain(&ApiError::new(k, "x"));
            assert!(!text.contains("{}") && !text.contains("{{"));
        }
    }

    #[test]
    fn tool_arguments_parse_or_flag() {
        assert_eq!(parse_args("{\"a\":1}")["a"], 1);
        assert_eq!(parse_args("")["a"], Value::Null);
        assert!(parse_args("{broken")["__invalid_arguments"].is_string());
    }

    #[test]
    fn openai_pairs_tool_calls_and_results() {
        let msgs = vec![
            Msg { role: "assistant".into(), parts: vec![Part::ToolUse { id: "1".into(), name: "n".into(), input: json!({}), extra: None }] },
            Msg { role: "user".into(), parts: vec![Part::ToolResult { id: "1".into(), content: "ok".into(), is_error: false }] },
        ];
        let out = openai_messages("sys", &msgs);
        assert_eq!(out[1]["tool_calls"][0]["id"], "1");
        assert_eq!(out[2]["tool_call_id"], "1");
    }
}
