//! The web_search tool: asks the AI service's own search when it has one, otherwise a public search page.

use crate::config::Provider;
use crate::provider;
use serde_json::{json, Value};

const MAX_RESULTS: usize = 8;

fn question(query: &str) -> String {
    format!(
        "Search the web for: {}\nAnswer with the most relevant results as a short list. For each give the title, the address and one line on what it says. Do not add anything that the search did not show.",
        query
    )
}

#[derive(Debug, PartialEq)]
enum Native {
    Anthropic,
    Gemini,
    OpenAi,
}

fn native_kind(p: &Provider) -> Option<Native> {
    let host = p.base_url.to_lowercase();
    if host.contains("://api.anthropic.com") {
        Some(Native::Anthropic)
    } else if host.contains("://generativelanguage.googleapis.com") {
        Some(Native::Gemini)
    } else if host.contains("://api.openai.com") {
        Some(Native::OpenAi)
    } else {
        None
    }
}

pub fn search(provider: Option<&Provider>, query: &str) -> (String, bool) {
    let query = query.trim();
    if query.is_empty() {
        return ("Missing required argument: query.".into(), true);
    }
    let mut note = String::new();
    if let Some(p) = provider {
        if let Some(kind) = native_kind(p) {
            match native(p, &kind, query) {
                Ok(text) if !text.trim().is_empty() => return (format!("{}\n[source: the search built into {}]", text.trim(), p.name), false),
                Ok(_) => note = "The search built into the AI service returned nothing; a public search page was used instead.\n".into(),
                Err(e) => note = format!("The search built into the AI service could not be used ({}); a public search page was used instead.\n", e),
            }
        }
    }
    match public_search(query) {
        Ok(text) => (format!("{}{}", note, text), false),
        Err(e) => (format!("{}Search failed: {}", note, e), true),
    }
}

fn native(p: &Provider, kind: &Native, query: &str) -> Result<String, String> {
    let (url, body, gemini_key) = match kind {
        Native::Anthropic => (
            provider::versioned(p, "messages"),
            json!({"model": p.model, "max_tokens": 1500, "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}], "messages": [{"role": "user", "content": question(query)}]}),
            None,
        ),
        Native::OpenAi => (
            format!("{}/responses", provider::base(p)),
            json!({"model": p.model, "tools": [{"type": "web_search"}], "input": question(query)}),
            None,
        ),
        Native::Gemini => (
            format!("https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent", p.model.trim_start_matches("models/")),
            json!({"contents": [{"parts": [{"text": question(query)}]}], "tools": [{"google_search": {}}]}),
            Some(p.key()),
        ),
    };
    let mut req = provider::agent(120).post(&url).set("content-type", "application/json");
    req = match gemini_key {
        Some(key) => req.set("x-goog-api-key", &key),
        None => provider::prepare(p, req),
    };
    let reply: Value = match req.send_json(body) {
        Ok(r) => r.into_json().map_err(|e| e.to_string())?,
        Err(ureq::Error::Status(code, r)) => return Err(format!("HTTP {}: {}", code, crate::util::clip(&r.into_string().unwrap_or_default(), 200))),
        Err(ureq::Error::Transport(t)) => return Err(t.to_string()),
    };
    Ok(match kind {
        Native::Anthropic => parse_anthropic(&reply),
        Native::OpenAi => parse_openai(&reply),
        Native::Gemini => parse_gemini(&reply),
    })
}

fn with_sources(text: String, sources: Vec<(String, String)>) -> String {
    let mut seen = std::collections::HashSet::new();
    let list: Vec<String> = sources
        .into_iter()
        .filter(|(_, url)| !url.is_empty() && seen.insert(url.clone()))
        .take(MAX_RESULTS)
        .map(|(title, url)| format!("- {} — {}", if title.is_empty() { "(no title)" } else { &title }, url))
        .collect();
    if list.is_empty() {
        text
    } else {
        format!("{}\n\nSources:\n{}", text.trim(), list.join("\n"))
    }
}

fn parse_anthropic(v: &Value) -> String {
    let mut text = String::new();
    let mut sources = vec![];
    for block in v["content"].as_array().into_iter().flatten() {
        match block["type"].as_str() {
            Some("text") => text.push_str(block["text"].as_str().unwrap_or("")),
            Some("web_search_tool_result") => {
                for r in block["content"].as_array().into_iter().flatten() {
                    sources.push((r["title"].as_str().unwrap_or("").to_string(), r["url"].as_str().unwrap_or("").to_string()));
                }
            }
            _ => {}
        }
    }
    with_sources(text, sources)
}

fn parse_openai(v: &Value) -> String {
    let mut text = String::new();
    let mut sources = vec![];
    for item in v["output"].as_array().into_iter().flatten() {
        if item["type"].as_str() != Some("message") {
            continue;
        }
        for c in item["content"].as_array().into_iter().flatten() {
            text.push_str(c["text"].as_str().unwrap_or(""));
            for a in c["annotations"].as_array().into_iter().flatten() {
                if a["type"].as_str() == Some("url_citation") {
                    sources.push((a["title"].as_str().unwrap_or("").to_string(), a["url"].as_str().unwrap_or("").to_string()));
                }
            }
        }
    }
    with_sources(text, sources)
}

fn parse_gemini(v: &Value) -> String {
    let cand = &v["candidates"][0];
    let mut text = String::new();
    for part in cand["content"]["parts"].as_array().into_iter().flatten() {
        text.push_str(part["text"].as_str().unwrap_or(""));
    }
    let sources = cand["groundingMetadata"]["groundingChunks"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|c| (c["web"]["title"].as_str().unwrap_or("").to_string(), c["web"]["uri"].as_str().unwrap_or("").to_string()))
        .collect();
    with_sources(text, sources)
}

fn encode(s: &str) -> String {
    let mut out = String::new();
    for b in s.bytes() {
        if b.is_ascii_alphanumeric() || b"-_.~".contains(&b) {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{:02X}", b));
        }
    }
    out
}

fn decode(s: &str) -> String {
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() && bytes[i + 1].is_ascii_hexdigit() && bytes[i + 2].is_ascii_hexdigit() {
            out.push(u8::from_str_radix(&s[i + 1..i + 3], 16).unwrap_or(b'?'));
            i += 3;
            continue;
        }
        out.push(if bytes[i] == b'+' { b' ' } else { bytes[i] });
        i += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

fn strip_tags(s: &str) -> String {
    let mut out = String::new();
    let mut inside = false;
    for c in s.chars() {
        match c {
            '<' => inside = true,
            '>' => inside = false,
            _ if !inside => out.push(c),
            _ => {}
        }
    }
    out.replace("&amp;", "&").replace("&quot;", "\"").replace("&#x27;", "'").replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">").split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Reads the results page of a public search site (no account or key needed).
fn parse_public(html: &str) -> Vec<(String, String, String)> {
    let mut out = vec![];
    let mut rest = html;
    while let Some(i) = rest.find("result__a") {
        rest = &rest[i..];
        let Some(h) = rest.find("href=\"") else { break };
        let after = &rest[h + 6..];
        let Some(end) = after.find('"') else { break };
        let mut url = after[..end].replace("&amp;", "&");
        if let Some(u) = url.find("uddg=") {
            let tail = &url[u + 5..];
            url = decode(tail.split('&').next().unwrap_or(tail));
        } else if url.starts_with("//") {
            url = format!("https:{}", url);
        }
        let Some(gt) = after[end..].find('>') else { break };
        let title_start = &after[end + gt + 1..];
        let title = strip_tags(title_start.split("</a>").next().unwrap_or(""));
        let snippet = match title_start.find("result__snippet") {
            Some(s) => {
                let t = &title_start[s..];
                t.find('>').map(|g| strip_tags(t[g + 1..].split("</a>").next().unwrap_or("").split("</td>").next().unwrap_or(""))).unwrap_or_default()
            }
            None => String::new(),
        };
        if url.starts_with("http") && !title.is_empty() {
            out.push((title, url, snippet));
        }
        rest = &rest[1..];
        if out.len() >= MAX_RESULTS {
            break;
        }
    }
    out
}

fn public_search(query: &str) -> Result<String, String> {
    let base = std::env::var("AGENT_SEARCH_URL").unwrap_or_else(|_| "https://html.duckduckgo.com/html/".into());
    let url = format!("{}?q={}", base, encode(query));
    let resp = provider::agent(30)
        .get(&url)
        .set("user-agent", "Mozilla/5.0 (compatible; agent)")
        .call()
        .map_err(|e| match e {
            ureq::Error::Status(c, _) => format!("the search page answered HTTP {}", c),
            ureq::Error::Transport(t) => t.to_string(),
        })?;
    let html = resp.into_string().map_err(|e| e.to_string())?;
    let found = parse_public(&html);
    if found.is_empty() {
        return Err("no results were found, or the search page refused the request. Try different words, or fetch a page you already know.".into());
    }
    let list: Vec<String> = found
        .iter()
        .enumerate()
        .map(|(i, (t, u, s))| format!("{}. {}\n   {}\n   {}", i + 1, t, u, s))
        .collect();
    Ok(format!("Search results for \"{}\":\n{}\n[source: a public search page]", query, list.join("\n")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn picks_the_service_own_search() {
        let mk = |u: &str| Provider { name: "x".into(), kind: "openai".into(), base_url: u.into(), api_key: String::new(), api_key_env: String::new(), model: "m".into(), auth: "bearer".into(), max_output_tokens: None };
        assert_eq!(native_kind(&mk("https://api.anthropic.com")), Some(Native::Anthropic));
        assert_eq!(native_kind(&mk("https://generativelanguage.googleapis.com/v1beta/openai")), Some(Native::Gemini));
        assert_eq!(native_kind(&mk("https://api.openai.com/v1")), Some(Native::OpenAi));
        assert_eq!(native_kind(&mk("http://localhost:11434/v1")), None);
    }

    #[test]
    fn reads_each_services_answer() {
        let a = json!({"content": [{"type": "text", "text": "Found it."}, {"type": "web_search_tool_result", "content": [{"title": "Page A", "url": "https://a.example/x"}, {"title": "Dup", "url": "https://a.example/x"}]}]});
        let t = parse_anthropic(&a);
        assert!(t.contains("Found it.") && t.contains("Page A — https://a.example/x") && !t.contains("Dup"));
        let o = json!({"output": [{"type": "web_search_call"}, {"type": "message", "content": [{"type": "output_text", "text": "Answer.", "annotations": [{"type": "url_citation", "title": "T", "url": "https://o.example"}]}]}]});
        let t = parse_openai(&o);
        assert!(t.contains("Answer.") && t.contains("T — https://o.example"));
        let g = json!({"candidates": [{"content": {"parts": [{"text": "Gem."}]}, "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://g.example", "title": "G"}}]}}]});
        let t = parse_gemini(&g);
        assert!(t.contains("Gem.") && t.contains("G — https://g.example"));
    }

    #[test]
    fn reads_a_public_results_page() {
        let html = r#"<div class="result"><a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1&amp;rut=abc">First <b>result</b></a><a class="result__snippet" href="x">About &amp; more</a></div>
<div class="result"><a class="result__a" href="https://plain.example/">Second</a></div>"#;
        let r = parse_public(html);
        assert_eq!(r.len(), 2);
        assert_eq!(r[0].0, "First result");
        assert_eq!(r[0].1, "https://example.com/a?b=1");
        assert_eq!(r[0].2, "About & more");
        assert_eq!(r[1].1, "https://plain.example/");
    }

    #[test]
    fn encodes_and_decodes() {
        assert_eq!(encode("a b&c"), "a%20b%26c");
        assert_eq!(decode("a%20b%26c"), "a b&c");
        assert_eq!(decode("100%"), "100%");
    }
}
