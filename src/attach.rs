//! Files attached to a message: images (sent as pictures) and text files (sent as text).

use crate::config::Config;
use crate::secrets;
use crate::session::{Part, Session};
use crate::util;
use std::path::{Path, PathBuf};

pub const MAX_TEXT: usize = 100_000;
pub const MAX_IMAGE: usize = 5 * 1024 * 1024;
pub const MAX_FILES: usize = 8;
pub const TEXT_PREFIX: &str = "[Attached file: ";

fn image_type(b: &[u8]) -> Option<(&'static str, &'static str)> {
    if b.starts_with(&[0x89, b'P', b'N', b'G']) {
        Some(("image/png", "png"))
    } else if b.starts_with(&[0xFF, 0xD8, 0xFF]) {
        Some(("image/jpeg", "jpg"))
    } else if b.starts_with(b"GIF8") {
        Some(("image/gif", "gif"))
    } else if b.len() > 12 && &b[0..4] == b"RIFF" && &b[8..12] == b"WEBP" {
        Some(("image/webp", "webp"))
    } else {
        None
    }
}

pub fn expand(path: &str) -> PathBuf {
    let p = path.trim().trim_matches(|c| c == '"' || c == '\'');
    if let Some(rest) = p.strip_prefix("~/") {
        return util::home().join(rest);
    }
    PathBuf::from(p)
}

/// The name of an attached text file when this part is one.
#[cfg(feature = "gtk-ui")]
pub fn text_name(text: &str) -> Option<String> {
    let rest = text.strip_prefix(TEXT_PREFIX)?;
    Some(rest.lines().next()?.trim_end_matches(']').to_string())
}

fn one(sess: &Session, cfg: &Config, raw: &str) -> Result<Vec<Part>, String> {
    let path = expand(raw);
    let name = path.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_else(|| raw.to_string());
    if !path.is_file() {
        return Err(format!("{} is not a file I can find.", raw.trim()));
    }
    let real = crate::sandbox::canonical(&path);
    for own in [util::config_dir(), util::data_dir()] {
        if real.starts_with(crate::sandbox::canonical(&own)) {
            return Err(format!("{} holds the app's own records (settings and keys), so it is not attached.", name));
        }
    }
    let bytes = std::fs::read(&path).map_err(|e| format!("Cannot read {}: {}", name, e))?;
    if let Some((media, ext)) = image_type(&bytes) {
        if bytes.len() > MAX_IMAGE {
            return Err(format!("{} is larger than 5 MB. Use a smaller copy.", name));
        }
        let dir = sess.dir().join("attachments");
        std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
        let file = dir.join(format!("{}.{}", util::random_hex(), ext));
        util::create_private(&file)
            .and_then(|mut f| std::io::Write::write_all(&mut f, &bytes))
            .map_err(|e| e.to_string())?;
        return Ok(vec![Part::Image { name, media_type: media.into(), file: file.to_string_lossy().to_string() }]);
    }
    let text = match String::from_utf8(bytes) {
        Ok(t) if !t.contains('\0') => t,
        _ => return Err(format!("{} is not an image or a text file. Only those can be attached. For other files, tell the agent where the file is and it can read it itself.", name)),
    };
    let mut plain = cfg.clone();
    plain.mask_secrets = false;
    let (text, _) = secrets::mask(&plain, &text);
    let (body, note) = if text.len() > MAX_TEXT {
        let cut = (0..=MAX_TEXT).rev().find(|i| text.is_char_boundary(*i)).unwrap_or(0);
        (text[..cut].to_string(), format!("\n[Only the first {} characters of {} were attached.]", MAX_TEXT, name))
    } else {
        (text, String::new())
    };
    Ok(vec![Part::Text { text: format!("{}{}]\n{}{}\n[End of {}]", TEXT_PREFIX, name, body, note, name) }])
}

/// The message parts for what the person typed plus the files attached to it.
pub fn build_parts(sess: &Session, cfg: &Config, text: &str, files: &[String]) -> Result<Vec<Part>, String> {
    if files.len() > MAX_FILES {
        return Err(format!("At most {} files can be attached to one message.", MAX_FILES));
    }
    let mut extra = vec![];
    for f in files {
        extra.extend(one(sess, cfg, f)?);
    }
    let typed = if text.trim().is_empty() && !extra.is_empty() { "Please look at the attached file(s).".to_string() } else { text.to_string() };
    let mut parts = vec![Part::Text { text: typed }];
    parts.extend(extra);
    Ok(parts)
}

pub fn base64(bytes: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(bytes.len() / 3 * 4 + 4);
    for c in bytes.chunks(3) {
        let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        out.push(T[(n >> 18) as usize & 63] as char);
        out.push(T[(n >> 12) as usize & 63] as char);
        out.push(if c.len() > 1 { T[(n >> 6) as usize & 63] as char } else { '=' });
        out.push(if c.len() > 2 { T[n as usize & 63] as char } else { '=' });
    }
    out
}

/// The picture as base64, or None when the file is gone.
pub fn image_data(file: &str) -> Option<String> {
    std::fs::read(Path::new(file)).ok().map(|b| base64(&b))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn base64_matches_known_values() {
        assert_eq!(base64(b""), "");
        assert_eq!(base64(b"f"), "Zg==");
        assert_eq!(base64(b"fo"), "Zm8=");
        assert_eq!(base64(b"foo"), "Zm9v");
        assert_eq!(base64(b"foobar"), "Zm9vYmFy");
    }

    #[test]
    fn image_types_are_found_by_content_not_name() {
        assert_eq!(image_type(&[0x89, b'P', b'N', b'G', 0, 0]).unwrap().0, "image/png");
        assert_eq!(image_type(&[0xFF, 0xD8, 0xFF, 0xE0]).unwrap().0, "image/jpeg");
        assert_eq!(image_type(b"RIFF\0\0\0\0WEBPVP8 ").unwrap().0, "image/webp");
        assert!(image_type(b"just text").is_none());
    }

    #[cfg(feature = "gtk-ui")]
    #[test]
    fn attached_text_name_is_recovered() {
        assert_eq!(text_name("[Attached file: notes.txt]\nhello\n[End of notes.txt]").as_deref(), Some("notes.txt"));
        assert_eq!(text_name("plain message"), None);
    }
}
