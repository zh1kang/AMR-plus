//! The repository inventory: every file with one status, the snapshot hash,
//! and the signals of the plan's selectors.
//!
//! The walk lists every file, including ignored and hidden ones, but does not
//! enter `.git` directories. Paths are sorted with `Path` ordering, which
//! compares components. Hidden paths are listed as `outside_scope`.

use std::path::{Component, Path, PathBuf};

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use super::select::{Selector, Signal, signals_for_file};
use crate::error::InventoryError;

/// Bytes inspected for a NUL byte when deciding that a file is binary.
const BINARY_PROBE_BYTES: usize = 8192;

/// The status of one inventory file.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FileStatus {
    /// A hidden or non-normal path component, or a path that leaves the root.
    OutsideScope,
    /// The file could not be read.
    Unreadable,
    /// Not a regular file (a symbolic link, for example).
    NonRegular,
    /// Larger than the file limit. Completion scans have no limit.
    Oversized,
    /// A NUL byte in the first 8 KiB.
    Binary,
    /// Not UTF-8.
    InvalidUtf8,
    /// Eligible text without a signal.
    NoMatch,
    /// Eligible text with at least one signal.
    Selected,
}

impl FileStatus {
    /// Readable UTF-8 text that a selector could match.
    #[must_use]
    pub fn is_eligible(self) -> bool {
        matches!(self, Self::NoMatch | Self::Selected)
    }

    /// The word the snapshot hash records: selection may vary with the plan,
    /// snapshot identity may not, so both eligible statuses hash alike.
    fn snapshot_word(self) -> &'static str {
        match self {
            Self::OutsideScope => "outside_scope",
            Self::Unreadable => "unreadable",
            Self::NonRegular => "non_regular",
            Self::Oversized => "oversized",
            Self::Binary => "binary",
            Self::InvalidUtf8 => "invalid_utf8",
            Self::NoMatch | Self::Selected => "eligible",
        }
    }
}

/// One line of `files.json`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FileRecord {
    /// Path relative to the root.
    pub path: PathBuf,
    /// Its status.
    pub status: FileStatus,
    /// Signals the plan's selectors emitted.
    pub signal_count: usize,
    /// Always false: completion scans keep every signal.
    pub truncated: bool,
}

/// File counts of one inventory pass.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Counts {
    /// Eligible files.
    pub eligible_files: usize,
    /// Eligible files that at least one selector's language and path admit.
    pub in_scope_files: usize,
    /// Files with at least one signal.
    pub signal_files: usize,
    /// Files without a signal, for any reason.
    pub dropped_files: usize,
}

/// The inventory of one snapshot under one set of selectors.
#[derive(Debug, Clone)]
pub struct Inventory {
    /// Every file, sorted by path.
    pub files: Vec<FileRecord>,
    /// Snapshot identity (see [`SnapshotHasher`]).
    pub snapshot: String,
    /// Signals of every selected file, in file order.
    pub signals: Vec<Signal>,
    /// File counts.
    pub counts: Counts,
}

impl Inventory {
    /// Whether a file could not be read.
    #[must_use]
    pub fn is_incomplete(&self) -> bool {
        self.files
            .iter()
            .any(|file| file.status == FileStatus::Unreadable)
    }

    /// Eligible paths, in inventory order.
    pub fn eligible(&self) -> impl Iterator<Item = &Path> {
        self.files
            .iter()
            .filter(|file| file.status.is_eligible())
            .map(|file| file.path.as_path())
    }
}

/// The snapshot hash: SHA-256 over, for each file in order, the SHA-256 of
/// its bytes (only for files that were read), the path length as eight
/// little-endian bytes, the path bytes and the status word.
#[derive(Default)]
pub struct SnapshotHasher(Sha256);

impl SnapshotHasher {
    /// Add one file. `content` is the digest of the bytes when they were read.
    pub fn add(&mut self, path: &Path, status: FileStatus, content: Option<&[u8]>) {
        if let Some(digest) = content {
            self.0.update(digest);
        }
        let bytes = path.as_os_str().as_encoded_bytes();
        self.0.update((bytes.len() as u64).to_le_bytes());
        self.0.update(bytes);
        self.0.update(status.snapshot_word());
    }

    /// The hexadecimal digest.
    #[must_use]
    pub fn finish(self) -> String {
        crate::digest::hex(&self.0.finalize())
    }
}

/// Walk `root` (canonical) and classify every file. With selectors, eligible
/// files are matched and their signals collected.
pub fn scan(root: &Path, selectors: &[Selector]) -> Result<Inventory, InventoryError> {
    if !root.is_dir() {
        return Err(InventoryError::NotADirectory(root.to_path_buf()));
    }
    let mut paths = Vec::new();
    walk(root, Path::new(""), &mut paths)?;
    paths.sort();

    let mut hasher = SnapshotHasher::default();
    let mut files = Vec::with_capacity(paths.len());
    let mut signals = Vec::new();
    let mut counts = Counts::default();
    for rel in paths {
        let (status, digest, file_signals) = inspect(root, &rel, selectors, &mut counts);
        hasher.add(&rel, status, digest.as_ref().map(<[u8; 32]>::as_slice));
        files.push(FileRecord {
            path: rel,
            status,
            signal_count: file_signals.len(),
            truncated: false,
        });
        signals.extend(file_signals);
    }
    Ok(Inventory {
        files,
        snapshot: hasher.finish(),
        signals,
        counts,
    })
}

/// Collect file and symbolic-link paths under `dir`, skipping `.git`
/// directories. Symbolic links are not followed.
fn walk(root: &Path, rel: &Path, out: &mut Vec<PathBuf>) -> Result<(), InventoryError> {
    let dir = root.join(rel);
    let entries = std::fs::read_dir(&dir)
        .map_err(|error| InventoryError::Enumerate(format!("{}: {error}", dir.display())))?;
    for entry in entries {
        let entry = entry
            .map_err(|error| InventoryError::Enumerate(format!("{}: {error}", dir.display())))?;
        let kind = entry.file_type().map_err(|error| {
            InventoryError::Enumerate(format!("{}: {error}", entry.path().display()))
        })?;
        let child = rel.join(entry.file_name());
        if kind.is_dir() {
            if entry.file_name() != ".git" {
                walk(root, &child, out)?;
            }
        } else if kind.is_file() || kind.is_symlink() {
            out.push(child);
        }
    }
    Ok(())
}

fn inspect(
    root: &Path,
    rel: &Path,
    selectors: &[Selector],
    counts: &mut Counts,
) -> (FileStatus, Option<[u8; 32]>, Vec<Signal>) {
    let mut drop = |status| {
        counts.dropped_files += 1;
        (status, None, Vec::new())
    };
    let hidden = rel.components().any(|part| match part {
        Component::Normal(name) => name.as_encoded_bytes().first() == Some(&b'.'),
        _ => true,
    });
    if hidden {
        return drop(FileStatus::OutsideScope);
    }
    let abs = root.join(rel);
    let Ok(meta) = std::fs::symlink_metadata(&abs) else {
        return drop(FileStatus::Unreadable);
    };
    if !meta.is_file() {
        return drop(FileStatus::NonRegular);
    }
    match abs.canonicalize() {
        Ok(path) if !path.starts_with(root) => return drop(FileStatus::OutsideScope),
        Err(_) => return drop(FileStatus::Unreadable),
        Ok(_) => {}
    }
    let Ok(bytes) = std::fs::read(&abs) else {
        return drop(FileStatus::Unreadable);
    };
    let digest: [u8; 32] = Sha256::digest(&bytes).into();
    let mut drop_read = |status| {
        counts.dropped_files += 1;
        (status, Some(digest), Vec::new())
    };
    if bytes.iter().take(BINARY_PROBE_BYTES).any(|&byte| byte == 0) {
        return drop_read(FileStatus::Binary);
    }
    let Ok(text) = String::from_utf8(bytes) else {
        return drop_read(FileStatus::InvalidUtf8);
    };
    counts.eligible_files += 1;
    counts.in_scope_files += usize::from(selectors.iter().any(|selector| selector.in_scope(rel)));
    let signals = signals_for_file(selectors, rel, &text);
    if signals.is_empty() {
        counts.dropped_files += 1;
        return (FileStatus::NoMatch, Some(digest), signals);
    }
    counts.signal_files += 1;
    (FileStatus::Selected, Some(digest), signals)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tree() -> tempfile::TempDir {
        let dir = tempfile::tempdir().expect("temp dir");
        let root = dir.path();
        std::fs::create_dir_all(root.join("src")).expect("mkdir");
        std::fs::create_dir_all(root.join(".git")).expect("mkdir");
        std::fs::create_dir_all(root.join(".github")).expect("mkdir");
        std::fs::write(root.join("src/a.py"), "eval(x)\n").expect("write");
        std::fs::write(root.join("bin.dat"), [0u8, 1, 2]).expect("write");
        std::fs::write(root.join("latin.txt"), [0xffu8, 0xfe]).expect("write");
        std::fs::write(root.join(".git/HEAD"), "ref").expect("write");
        std::fs::write(root.join(".github/ci.yml"), "x").expect("write");
        dir
    }

    #[test]
    fn scan_should_classify_every_file_and_skip_git_directories() {
        let dir = tree();
        let root = dir.path().canonicalize().expect("canonical");
        let inventory = scan(&root, &[]).expect("scan");
        let statuses: Vec<_> = inventory
            .files
            .iter()
            .map(|file| (file.path.to_string_lossy().into_owned(), file.status))
            .collect();
        assert_eq!(
            statuses,
            vec![
                (".github/ci.yml".into(), FileStatus::OutsideScope),
                ("bin.dat".into(), FileStatus::Binary),
                ("latin.txt".into(), FileStatus::InvalidUtf8),
                ("src/a.py".into(), FileStatus::NoMatch),
            ]
        );
    }

    #[test]
    fn snapshot_should_not_depend_on_the_selectors() {
        let dir = tree();
        let root = dir.path().canonicalize().expect("canonical");
        let plain = scan(&root, &[]).expect("scan");
        let selector = Selector {
            id: "r".into(),
            langs: Vec::new(),
            path_prefix: None,
            matcher: super::super::select::Matcher::Lexical(regex::Regex::new("eval").expect("re")),
        };
        let selected = scan(&root, &[selector]).expect("scan");
        assert_eq!(plain.snapshot, selected.snapshot);
        assert_eq!(selected.counts.signal_files, 1);
    }

    #[test]
    fn snapshot_should_change_when_a_byte_changes() {
        let dir = tree();
        let root = dir.path().canonicalize().expect("canonical");
        let before = scan(&root, &[]).expect("scan").snapshot;
        std::fs::write(root.join("src/a.py"), "eval(y)\n").expect("write");
        assert_ne!(before, scan(&root, &[]).expect("scan").snapshot);
    }

    #[cfg(unix)]
    #[test]
    fn scan_should_list_symbolic_links_as_non_regular() {
        let dir = tree();
        let root = dir.path().canonicalize().expect("canonical");
        std::os::unix::fs::symlink("/etc/hosts", root.join("link")).expect("symlink");
        let inventory = scan(&root, &[]).expect("scan");
        let link = inventory
            .files
            .iter()
            .find(|file| file.path == Path::new("link"));
        assert_eq!(link.map(|file| file.status), Some(FileStatus::NonRegular));
    }
}
