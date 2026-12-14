//! Hides secret values from what the agent reads, so they are not sent to the AI service or saved in sessions.

use crate::config::Config;

pub const MARK: &str = "[hidden:";

fn token_char(c: char) -> bool {
    c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | '.')
}

fn looks_secret_token(t: &str) -> bool {
    let n = t.len();
    let starts = |p: &str| t.starts_with(p);
    (starts("sk-") && n >= 20)
        || (starts("AIza") && n >= 35)
        || (["ghp_", "gho_", "ghs_", "ghu_", "ghr_"].iter().any(|p| starts(p)) && n >= 30)
        || (starts("github_pat_") && n >= 30)
        || (starts("glpat-") && n >= 20)
        || (starts("hf_") && n >= 30)
        || (starts("ya29.") && n >= 30)
        || (starts("AKIA") && n == 20 && t.chars().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit()))
        || (starts("xox") && t.as_bytes().get(3).map_or(false, |b| b"baprs".contains(b)) && t.as_bytes().get(4) == Some(&b'-') && n >= 20)
}

fn mask_tokens(line: &str, count: &mut usize) -> String {
    let mut out = String::with_capacity(line.len());
    let mut tok = String::new();
    let flush = |tok: &mut String, out: &mut String, count: &mut usize| {
        if looks_secret_token(tok) {
            out.push_str("[hidden:key]");
            *count += 1;
        } else {
            out.push_str(tok);
        }
        tok.clear();
    };
    for c in line.chars() {
        if token_char(c) {
            tok.push(c);
        } else {
            flush(&mut tok, &mut out, count);
            out.push(c);
        }
    }
    flush(&mut tok, &mut out, count);
    out
}

const NAMES: &[&str] = &[
    "password", "passwd", "passphrase", "secret", "token", "api_key", "apikey", "api-key", "access_key", "private_key", "client_secret",
];

fn mask_assignment(line: &str, count: &mut usize) -> String {
    let lower = line.to_ascii_lowercase();
    if let Some(i) = lower.find("bearer ") {
        let start = i + 7;
        let rest = &line[start..];
        let len = rest.find(|c: char| !(token_char(c) || c == '+' || c == '/' || c == '=')).unwrap_or(rest.len());
        if len >= 12 {
            *count += 1;
            return format!("{}[hidden:token]{}", &line[..start], &rest[len..]);
        }
    }
    for name in NAMES {
        let mut from = 0;
        while let Some(p) = lower[from..].find(name) {
            let at = from + p;
            let after = at + name.len();
            from = after;
            let tail = &line[after..];
            let sep = tail.find(|c: char| !(c == '"' || c == '\'' || c == ' ' || c == '\t' || c.is_ascii_alphanumeric() || c == '_'));
            let Some(s) = sep else { continue };
            let between = &tail[..s];
            if between.chars().any(|c| c.is_ascii_alphanumeric()) {
                continue;
            }
            let sc = tail[s..].chars().next().unwrap();
            if sc != '=' && sc != ':' {
                continue;
            }
            let val_start = after + s + 1;
            let rest = &line[val_start..];
            let lead = rest.len() - rest.trim_start().len();
            let rest2 = &rest[lead..];
            let (open, body) = match rest2.chars().next() {
                Some(q @ ('"' | '\'')) => (Some(q), &rest2[1..]),
                _ => (None, rest2),
            };
            let end = match open {
                Some(q) => body.find(q).unwrap_or(body.len()),
                None => body.find(|c: char| c.is_whitespace() || c == ',' || c == ';' || c == '"' || c == '\'').unwrap_or(body.len()),
            };
            let value = &body[..end];
            let placeholder = value.starts_with("${") || value.starts_with('<') || value.starts_with('$') || value.starts_with("[hidden:") || value.starts_with("{{");
            if value.len() < 8 || value.contains(' ') || placeholder {
                continue;
            }
            *count += 1;
            let vs = val_start + lead + if open.is_some() { 1 } else { 0 };
            return format!("{}[hidden:value]{}", &line[..vs], &line[vs + end..]);
        }
    }
    line.to_string()
}

/// Returns the text with secrets replaced by "[hidden:...]" and how many were hidden.
pub fn mask(cfg: &Config, text: &str) -> (String, usize) {
    let mut count = 0usize;
    let mut text = text.to_string();
    for p in &cfg.providers {
        let k = p.key();
        if k.len() >= 8 && text.contains(&k) {
            count += text.matches(&k).count();
            text = text.replace(&k, "[hidden:app-key]");
        }
    }
    if !cfg.mask_secrets {
        return (text, count);
    }
    let mut out = String::with_capacity(text.len());
    let mut in_pem = false;
    for (i, line) in text.split('\n').enumerate() {
        if i > 0 {
            out.push('\n');
        }
        if in_pem {
            if line.contains("-----END ") {
                in_pem = false;
            }
            continue;
        }
        if line.contains("-----BEGIN ") && line.contains("PRIVATE KEY-----") {
            count += 1;
            out.push_str("[hidden:private-key]");
            if !line.contains("-----END ") {
                in_pem = true;
            }
            continue;
        }
        let a = mask_tokens(line, &mut count);
        out.push_str(&mask_assignment(&a, &mut count));
    }
    (out, count)
}

pub fn has_placeholder(s: &str) -> bool {
    s.contains(MARK)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cfg(on: bool) -> Config {
        let mut c = Config::default();
        c.mask_secrets = on;
        c
    }

    #[test]
    fn hides_known_token_shapes() {
        let (o, n) = mask(&cfg(true), "key sk-abcdefghijklmnopqrstuvwx and ghp_abcdefghijklmnopqrstuvwxyz0123456789 end");
        assert_eq!(n, 2);
        assert!(!o.contains("sk-abc") && !o.contains("ghp_") && o.contains("end"));
    }

    #[test]
    fn hides_assignments_but_not_ordinary_text() {
        let (o, n) = mask(&cfg(true), "DB_PASSWORD=hunter2hunter2\n\"api_key\": \"abcd1234efgh\"\nthe token is short\ntoken: string\nPASSWORD=${PASSWORD}");
        assert_eq!(n, 2, "{}", o);
        assert!(!o.contains("hunter2") && !o.contains("abcd1234efgh"));
        assert!(o.contains("the token is short") && o.contains("token: string") && o.contains("${PASSWORD}"));
    }

    #[test]
    fn hides_private_key_blocks_and_bearer() {
        let t = "a\n-----BEGIN RSA PRIVATE KEY-----\nMIIabc\nxyz\n-----END RSA PRIVATE KEY-----\nb\nAuthorization: Bearer abcdef0123456789xyz\n";
        let (o, n) = mask(&cfg(true), t);
        assert_eq!(n, 2);
        assert!(!o.contains("MIIabc") && !o.contains("abcdef0123") && o.contains("\nb\n"));
    }

    #[test]
    fn app_keys_always_hidden_even_when_masking_is_off() {
        let mut c = cfg(false);
        c.providers.push(crate::config::Provider {
            name: "x".into(), kind: "openai".into(), base_url: "u".into(), api_key: "my-real-key-12345".into(),
            api_key_env: String::new(), model: "m".into(), auth: "bearer".into(), max_output_tokens: None,
        });
        let (o, n) = mask(&c, "x my-real-key-12345 y password=hunter2hunter2");
        assert_eq!(n, 1);
        assert!(!o.contains("my-real-key") && o.contains("hunter2hunter2"));
    }
}
