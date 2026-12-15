//! The read scope: which paths a tool may open.

use std::path::{Component, Path, PathBuf};

use serde_json::Value;

use crate::error::ToolError;

/// The canonical scan root that bounds every file access of a tool.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ReadScope {
    root: PathBuf,
}

/// A requested path that the scope admitted.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ScopedPath {
    requested: String,
    target: Target,
}

#[derive(Debug, Clone, PartialEq, Eq)]
enum Target {
    /// The canonical path of an existing file or directory inside the root.
    Inside(PathBuf),
    /// The path could not be resolved; nothing may be opened.
    Unresolved,
}

/// A requested path that resolves outside the root or through a hidden
/// component.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OutsideScope(pub String);

impl ReadScope {
    /// The scope of `root`, which is canonicalized.
    pub fn new(root: &Path) -> std::io::Result<Self> {
        Ok(Self {
            root: std::fs::canonicalize(root)?,
        })
    }

    /// The canonical root.
    #[must_use]
    pub fn root(&self) -> &Path {
        &self.root
    }

    /// Resolve `requested`, absolute or relative to the root.
    ///
    /// An existing path is canonicalized, so `..` and symbolic links are
    /// followed before the check. A path that cannot be canonicalized is
    /// checked as written and is admitted only as [`ScopedPath::canonical`]
    /// `None`: tools treat it as missing and open nothing.
    pub fn resolve(&self, requested: &str) -> Result<ScopedPath, OutsideScope> {
        let raw = Path::new(requested);
        let absolute = if raw.is_absolute() {
            raw.to_path_buf()
        } else {
            self.root.join(raw)
        };
        let (checked, target) = match std::fs::canonicalize(&absolute) {
            Ok(canonical) => (canonical.clone(), Target::Inside(canonical)),
            Err(_) => (absolute, Target::Unresolved),
        };
        if admits(&self.root, &checked) {
            Ok(ScopedPath {
                requested: requested.to_owned(),
                target,
            })
        } else {
            Err(OutsideScope(requested.to_owned()))
        }
    }

    /// Whether `path`, absolute or relative to the root, may be read.
    #[must_use]
    pub fn allows(&self, path: &Path) -> bool {
        self.resolve(&path.to_string_lossy()).is_ok()
    }

    /// The gate every call passes before it runs: each non-empty string
    /// argument `file_path` and `path` must resolve inside the scope. A call
    /// without one reads the root, which is always in scope.
    pub fn check_paths(&self, input: &Value) -> Result<(), ToolError> {
        for key in ["file_path", "path"] {
            if let Some(requested) = input
                .get(key)
                .and_then(Value::as_str)
                .filter(|s| !s.is_empty())
            {
                self.resolve(requested)?;
            }
        }
        Ok(())
    }
}

impl ScopedPath {
    /// The path as the caller wrote it.
    #[must_use]
    pub fn requested(&self) -> &str {
        &self.requested
    }

    /// The canonical path inside the root, or `None` when the path does not
    /// resolve (it does not exist, or a component cannot be read).
    #[must_use]
    pub fn canonical(&self) -> Option<&Path> {
        match &self.target {
            Target::Inside(path) => Some(path),
            Target::Unresolved => None,
        }
    }
}

impl From<OutsideScope> for ToolError {
    fn from(outside: OutsideScope) -> Self {
        Self::PermissionDenied(format!(
            "read outside the scan scope is not allowed: {}",
            outside.0
        ))
    }
}

/// Whether `path` lies under `root` with no hidden component below it. Pure:
/// both paths are taken as written, so callers pass canonical paths when the
/// file exists.
#[must_use]
pub fn admits(root: &Path, path: &Path) -> bool {
    let Ok(rel) = path.strip_prefix(root) else {
        return false;
    };
    !rel.components().any(|component| {
        matches!(component, Component::Normal(name)
            if name.to_string_lossy().starts_with('.'))
    })
}

/// Whether a glob pattern escapes the base it is joined to: it is absolute
/// on some platform, or it has a `..` segment under either separator.
#[must_use]
pub fn glob_pattern_escapes(pattern: &str) -> bool {
    let bytes = pattern.as_bytes();
    let leading_separator = matches!(bytes.first(), Some(b'/' | b'\\'));
    let drive_prefix = bytes.len() >= 2 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':';
    let has_parent = pattern.split(['/', '\\']).any(|segment| segment == "..");
    Path::new(pattern).is_absolute() || leading_separator || drive_prefix || has_parent
}
