//! Updates from the project's GitHub releases, for builds without an update signing key
//! (ADR-057).
//!
//! The release workflow compiles the repository name in (`TALENTLENS_UPDATE_REPO`); local
//! and CI test builds have none and never contact a server. A check reads the latest
//! published release; an install downloads that release's installer for this platform,
//! checks its SHA-256 against the release's `SHA256SUMS.txt`, starts it and quits the app.
//! Nothing runs without the user pressing "Install".

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};

const REPO: Option<&str> = option_env!("TALENTLENS_UPDATE_REPO");
const SUMS: &str = "SHA256SUMS.txt";
const USER_AGENT: &str = "TalentLens-updater";

#[derive(Debug, Serialize, Clone, PartialEq)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum ReleaseCheck {
    NotConfigured,
    Current,
    Available {
        version: String,
        notes: Option<String>,
        asset: String,
        size: u64,
    },
}

#[derive(Debug, Deserialize)]
struct Release {
    tag_name: String,
    body: Option<String>,
    #[serde(default)]
    draft: bool,
    #[serde(default)]
    prerelease: bool,
    assets: Vec<Asset>,
}

#[derive(Debug, Deserialize, Clone)]
struct Asset {
    name: String,
    size: u64,
    browser_download_url: String,
}

/// File-name suffix of the installer this platform updates with.
fn platform_suffix() -> Option<&'static str> {
    if cfg!(target_os = "windows") {
        Some("_x64-setup.exe")
    } else if cfg!(all(target_os = "macos", target_arch = "aarch64")) {
        Some("_aarch64.dmg")
    } else {
        None
    }
}

fn parse_version(tag: &str) -> Option<semver::Version> {
    semver::Version::parse(tag.trim().trim_start_matches('v')).ok()
}

/// Picks the installer from a release if it is newer than `current` and has a checksum file.
fn evaluate(release: &Release, current: &semver::Version, suffix: &str) -> ReleaseCheck {
    let Some(version) = parse_version(&release.tag_name) else {
        return ReleaseCheck::Current;
    };
    if release.draft || release.prerelease || &version <= current {
        return ReleaseCheck::Current;
    }
    let has_sums = release.assets.iter().any(|a| a.name == SUMS);
    match release.assets.iter().find(|a| a.name.ends_with(suffix)) {
        Some(a) if has_sums => ReleaseCheck::Available {
            version: version.to_string(),
            notes: release.body.clone().filter(|b| !b.trim().is_empty()),
            asset: a.name.clone(),
            size: a.size,
        },
        _ => ReleaseCheck::Current,
    }
}

/// Finds the expected hash for `name` in a `sha256sum`-style file.
fn expected_sha256(sums: &str, name: &str) -> Option<String> {
    sums.lines().find_map(|line| {
        let mut parts = line.split_whitespace();
        let hash = parts.next()?;
        let file = parts.next()?.trim_start_matches('*');
        (file == name && hash.len() == 64 && hash.chars().all(|c| c.is_ascii_hexdigit()))
            .then(|| hash.to_ascii_lowercase())
    })
}

fn sha256_hex(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

fn client() -> Result<reqwest::Client, String> {
    // The same TLS provider the updater plugin installs; ring keeps the build free of a C toolchain.
    #[allow(deprecated)]
    if rustls::crypto::CryptoProvider::get_default().is_none() {
        let _ = rustls::crypto::ring::default_provider().install_default();
    }
    reqwest::Client::builder()
        .user_agent(USER_AGENT)
        .timeout(std::time::Duration::from_secs(600))
        .build()
        .map_err(|e| e.to_string())
}

async fn latest(client: &reqwest::Client, repo: &str) -> Result<Release, String> {
    client
        .get(format!(
            "https://api.github.com/repos/{repo}/releases/latest"
        ))
        .header("Accept", "application/vnd.github+json")
        .send()
        .await
        .and_then(|r| r.error_for_status())
        .map_err(|e| e.to_string())?
        .json::<Release>()
        .await
        .map_err(|e| e.to_string())
}

async fn download(client: &reqwest::Client, url: &str) -> Result<Vec<u8>, String> {
    let resp = client
        .get(url)
        .send()
        .await
        .and_then(|r| r.error_for_status())
        .map_err(|e| e.to_string())?;
    resp.bytes()
        .await
        .map(|b| b.to_vec())
        .map_err(|e| e.to_string())
}

pub async fn check(current: &semver::Version) -> Result<ReleaseCheck, String> {
    let (Some(repo), Some(suffix)) = (REPO, platform_suffix()) else {
        return Ok(ReleaseCheck::NotConfigured);
    };
    let release = latest(&client()?, repo).await?;
    Ok(evaluate(&release, current, suffix))
}

/// Downloads and verifies the installer of `version`, returning its path.
pub async fn fetch(
    current: &semver::Version,
    version: &str,
    dir: &Path,
) -> Result<PathBuf, String> {
    let (Some(repo), Some(suffix)) = (REPO, platform_suffix()) else {
        return Err("no update channel".into());
    };
    fetch_from(repo, suffix, current, version, dir).await
}

async fn fetch_from(
    repo: &str,
    suffix: &str,
    current: &semver::Version,
    version: &str,
    dir: &Path,
) -> Result<PathBuf, String> {
    let client = client()?;
    let release = latest(&client, repo).await?;
    let ReleaseCheck::Available {
        version: found,
        asset,
        ..
    } = evaluate(&release, current, suffix)
    else {
        return Err("no newer release".into());
    };
    if found != version {
        return Err("the latest release changed; check again".into());
    }
    let url_of = |name: &str| {
        release
            .assets
            .iter()
            .find(|a| a.name == name)
            .map(|a| a.browser_download_url.clone())
            .ok_or_else(|| format!("{name} is missing from the release"))
    };
    let sums = String::from_utf8(download(&client, &url_of(SUMS)?).await?)
        .map_err(|_| "checksum file is not text".to_string())?;
    let expected =
        expected_sha256(&sums, &asset).ok_or_else(|| format!("no checksum for {asset}"))?;
    let bytes = download(&client, &url_of(&asset)?).await?;
    if sha256_hex(&bytes) != expected {
        return Err("the download does not match its checksum".into());
    }
    std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    let path = dir.join(&asset);
    std::fs::write(&path, &bytes).map_err(|e| e.to_string())?;
    Ok(path)
}

/// Starts the verified installer. On Windows the NSIS installer runs in passive mode, replaces
/// the app and starts it again (`/P /UPDATE /R`, the flags the Tauri updater uses); the caller
/// then quits so the files are free. On macOS the disk image opens for the usual drag to
/// Applications.
pub fn launch(path: &Path) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        // `start` goes through ShellExecute, so a per-machine install can still ask for elevation.
        std::process::Command::new("cmd")
            .args(["/C", "start", ""])
            .arg(path)
            .args(["/P", "/UPDATE", "/R"])
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
    #[cfg(target_os = "macos")]
    {
        std::process::Command::new("open")
            .arg(path)
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    {
        let _ = path;
        Err("updates are not supported on this platform".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Against the real latest release: `TALENTLENS_LIVE_REPO=owner/name cargo test -- --ignored`.
    #[test]
    #[ignore]
    fn live_latest_release_downloads_and_verifies() {
        let repo = std::env::var("TALENTLENS_LIVE_REPO").expect("TALENTLENS_LIVE_REPO");
        let old = semver::Version::parse("0.0.1").unwrap();
        let dir = std::env::temp_dir().join("talentlens-live-update");
        tauri::async_runtime::block_on(async {
            let release = latest(&client().unwrap(), &repo).await.unwrap();
            let ReleaseCheck::Available {
                version,
                asset,
                size,
                ..
            } = evaluate(&release, &old, WIN)
            else {
                panic!("latest release offers no Windows installer with checksums");
            };
            let path = fetch_from(&repo, WIN, &old, &version, &dir).await.unwrap();
            assert_eq!(std::fs::metadata(&path).unwrap().len(), size);
            assert!(path.ends_with(&asset));
            let _ = std::fs::remove_dir_all(&dir);
        });
    }

    fn asset(name: &str) -> Asset {
        Asset {
            name: name.into(),
            size: 10,
            browser_download_url: format!("https://example.invalid/{name}"),
        }
    }

    fn release(tag: &str, names: &[&str]) -> Release {
        Release {
            tag_name: tag.into(),
            body: Some("notes".into()),
            draft: false,
            prerelease: false,
            assets: names.iter().map(|n| asset(n)).collect(),
        }
    }

    const WIN: &str = "_x64-setup.exe";

    #[test]
    fn newer_release_with_checksums_is_offered() {
        let r = release("v0.9.4", &["TalentLens_0.9.4_x64-setup.exe", SUMS, "x.msi"]);
        let cur = semver::Version::parse("0.9.3").unwrap();
        assert_eq!(
            evaluate(&r, &cur, WIN),
            ReleaseCheck::Available {
                version: "0.9.4".into(),
                notes: Some("notes".into()),
                asset: "TalentLens_0.9.4_x64-setup.exe".into(),
                size: 10,
            }
        );
    }

    #[test]
    fn same_older_unsummed_or_draft_releases_are_not_offered() {
        let cur = semver::Version::parse("0.9.3").unwrap();
        let names = ["TalentLens_0.9.3_x64-setup.exe", SUMS];
        assert_eq!(
            evaluate(&release("v0.9.3", &names), &cur, WIN),
            ReleaseCheck::Current
        );
        assert_eq!(
            evaluate(&release("v0.9.2", &names), &cur, WIN),
            ReleaseCheck::Current
        );
        let no_sums = release("v1.0.0", &["TalentLens_1.0.0_x64-setup.exe"]);
        assert_eq!(evaluate(&no_sums, &cur, WIN), ReleaseCheck::Current);
        let mut draft = release("v1.0.0", &["TalentLens_1.0.0_x64-setup.exe", SUMS]);
        draft.draft = true;
        assert_eq!(evaluate(&draft, &cur, WIN), ReleaseCheck::Current);
        assert_eq!(
            evaluate(&release("latest", &names), &cur, WIN),
            ReleaseCheck::Current
        );
    }

    #[test]
    fn checksum_lines_are_matched_by_exact_name() {
        let h = "a".repeat(64);
        let sums = format!(
            "{h}  TalentLens_1.0.0_x64-setup.exe.sig\n{h}  *TalentLens_1.0.0_x64-setup.exe\n"
        );
        assert_eq!(
            expected_sha256(&sums, "TalentLens_1.0.0_x64-setup.exe"),
            Some(h)
        );
        assert_eq!(expected_sha256("zz  a.exe", "a.exe"), None);
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }
}
