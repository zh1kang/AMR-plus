//! The write-once artifact directory of one scan attempt.

use std::io::Write;
use std::path::{Path, PathBuf};

use serde::Serialize;
use serde::de::DeserializeOwned;

use crate::error::ArtifactError;

/// The attempt directory. Every file is written once, through a temporary
/// file that is synced and then linked without replacing an existing file.
#[derive(Debug)]
pub struct ArtifactStore {
    dir: PathBuf,
}

impl ArtifactStore {
    /// Create `path` as a new directory with mode 0700. The directory must not
    /// exist and must be outside `scan_root` (canonical).
    pub fn create(path: &Path, scan_root: &Path) -> Result<Self, ArtifactError> {
        let name = path
            .file_name()
            .ok_or_else(|| ArtifactError::Location(path.to_path_buf()))?;
        let parent = path
            .parent()
            .filter(|parent| !parent.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        let parent = parent
            .canonicalize()
            .map_err(|source| ArtifactError::io(parent, source))?;
        let dir = parent.join(name);
        if dir.starts_with(scan_root) {
            return Err(ArtifactError::InsideScanRoot(dir));
        }
        std::fs::create_dir(&dir).map_err(|source| ArtifactError::io(&dir, source))?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700))
                .map_err(|source| ArtifactError::io(&dir, source))?;
        }
        Ok(Self { dir })
    }

    /// The canonical attempt directory.
    #[must_use]
    pub fn dir(&self) -> &Path {
        &self.dir
    }

    /// Write `value` as pretty JSON (two spaces, no trailing newline).
    pub fn write_json(&self, name: &str, value: &impl Serialize) -> Result<(), ArtifactError> {
        let bytes = pretty_json(value)
            .map_err(|source| ArtifactError::json(&self.dir.join(name), source))?;
        self.write_bytes(name, &bytes)
    }

    /// Write raw bytes once.
    pub fn write_bytes(&self, name: &str, bytes: &[u8]) -> Result<(), ArtifactError> {
        let path = self.dir.join(name);
        let mut temp = tempfile::NamedTempFile::new_in(&self.dir)
            .map_err(|source| ArtifactError::io(&path, source))?;
        temp.write_all(bytes)
            .and_then(|()| temp.as_file().sync_all())
            .map_err(|source| ArtifactError::io(&path, source))?;
        temp.persist_noclobber(&path).map_err(|error| {
            if error.error.kind() == std::io::ErrorKind::AlreadyExists {
                ArtifactError::Exists(path.clone())
            } else {
                ArtifactError::io(&path, error.error)
            }
        })?;
        Ok(())
    }

    /// Read a JSON artifact of this attempt, or `None` when it does not exist.
    pub fn read_json<T: DeserializeOwned>(&self, name: &str) -> Result<Option<T>, ArtifactError> {
        read_json_optional(&self.dir.join(name))
    }
}

/// Pretty JSON with two-space indentation and no trailing newline, the byte
/// format of every JSON artifact.
pub fn pretty_json(value: &impl Serialize) -> Result<Vec<u8>, serde_json::Error> {
    serde_json::to_vec_pretty(value)
}

/// Read and parse a JSON file, or `None` when it does not exist.
pub fn read_json_optional<T: DeserializeOwned>(path: &Path) -> Result<Option<T>, ArtifactError> {
    match std::fs::read(path) {
        Ok(bytes) => serde_json::from_slice(&bytes)
            .map(Some)
            .map_err(|source| ArtifactError::json(path, source)),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(source) => Err(ArtifactError::io(path, source)),
    }
}

/// Read and parse a JSON file that must exist.
pub fn read_json<T: DeserializeOwned>(path: &Path) -> Result<T, ArtifactError> {
    read_json_optional(path)?
        .ok_or_else(|| ArtifactError::io(path, std::io::Error::from(std::io::ErrorKind::NotFound)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn write_json_should_refuse_a_second_write_of_the_same_name() {
        let root = tempfile::tempdir().expect("temp dir");
        let scan = tempfile::tempdir().expect("temp dir");
        let store =
            ArtifactStore::create(&root.path().join("attempt"), scan.path()).expect("store");
        store
            .write_json("a.json", &serde_json::json!({"b": 1}))
            .expect("first write");
        let second = store.write_json("a.json", &serde_json::json!({"b": 2}));
        assert!(matches!(second, Err(ArtifactError::Exists(_))));
    }

    #[test]
    fn write_json_should_use_two_space_indentation_without_a_trailing_newline() {
        let root = tempfile::tempdir().expect("temp dir");
        let scan = tempfile::tempdir().expect("temp dir");
        let store =
            ArtifactStore::create(&root.path().join("attempt"), scan.path()).expect("store");
        store
            .write_json("a.json", &serde_json::json!({"b": [1]}))
            .expect("write");
        let bytes = std::fs::read(store.dir().join("a.json")).expect("read");
        assert_eq!(bytes, b"{\n  \"b\": [\n    1\n  ]\n}");
    }

    #[test]
    fn create_should_refuse_a_directory_inside_the_scan_root() {
        let scan = tempfile::tempdir().expect("temp dir");
        let root = scan.path().canonicalize().expect("canonical");
        let result = ArtifactStore::create(&root.join("attempt"), &root);
        assert!(matches!(result, Err(ArtifactError::InsideScanRoot(_))));
    }

    #[test]
    fn json_objects_should_serialize_with_sorted_keys() {
        // Records built from `serde_json::Value` rely on sorted maps; the
        // `preserve_order` feature of serde_json would change artifact bytes.
        let value = serde_json::json!({"b": 1, "a": 2});
        assert_eq!(value.to_string(), r#"{"a":2,"b":1}"#);
    }
}
