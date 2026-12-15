//! Property tests of the read scope over a tree with `..`, symbolic links
//! and hidden components.
#![cfg(unix)]
#![allow(clippy::unwrap_used, clippy::expect_used)]

use std::os::unix::fs::symlink;
use std::path::{Component, Path, PathBuf};

use amr::tool::{ReadScope, admits};
use proptest::prelude::*;
use proptest::test_runner::{Config, TestRunner};
use serde_json::json;

const NAMES: &[&str] = &[
    "a",
    "b",
    "file.txt",
    ".hidden",
    ".env",
    "..",
    ".",
    "link_in",
    "link_file",
    "link_out",
    "link_out_file",
    "link_hidden",
    "up",
    "loop",
    "dangling",
    "missing",
    "secret.txt",
    "outside",
    "root",
];

/// `base/root` is the scope; `base/outside` is not.
fn tree(base: &Path) -> PathBuf {
    let root = base.join("root");
    let outside = base.join("outside");
    for dir in [root.join("a/b"), root.join(".hidden"), outside.join(".hid")] {
        std::fs::create_dir_all(dir).unwrap();
    }
    for file in [
        root.join("a/file.txt"),
        root.join("a/b/file.txt"),
        root.join("a/.env"),
        root.join(".hidden/file.txt"),
        outside.join("secret.txt"),
        outside.join(".hid/file.txt"),
    ] {
        std::fs::write(file, "x\n").unwrap();
    }
    symlink("a", root.join("link_in")).unwrap();
    symlink("a/file.txt", root.join("link_file")).unwrap();
    symlink("../outside", root.join("link_out")).unwrap();
    symlink("../outside/secret.txt", root.join("link_out_file")).unwrap();
    symlink(".hidden", root.join("link_hidden")).unwrap();
    symlink("..", root.join("a/up")).unwrap();
    symlink("loop", root.join("a/loop")).unwrap();
    symlink("nowhere", root.join("dangling")).unwrap();
    std::fs::canonicalize(root).unwrap()
}

fn requested() -> impl Strategy<Value = (usize, Vec<&'static str>)> {
    (
        0..4usize,
        prop::collection::vec(prop::sample::select(NAMES), 0..7),
    )
}

fn spell(root: &Path, (prefix, names): &(usize, Vec<&str>)) -> String {
    let joined = names.join("/");
    match prefix {
        0 => joined,
        1 => format!("{}/{joined}", root.display()),
        2 => format!("{}/{joined}", root.parent().unwrap().display()),
        _ => format!("/{joined}"),
    }
}

fn hidden_below(root: &Path, path: &Path) -> bool {
    path.strip_prefix(root)
        .unwrap()
        .components()
        .any(|c| matches!(c, Component::Normal(name) if name.to_string_lossy().starts_with('.')))
}

#[test]
fn resolve_should_never_admit_an_existing_path_outside_the_root_or_hidden() {
    let base = tempfile::tempdir().unwrap();
    let root = tree(&std::fs::canonicalize(base.path()).unwrap());
    let scope = ReadScope::new(&root).unwrap();
    let mut runner = TestRunner::new(Config {
        cases: 2048,
        ..Config::default()
    });
    runner
        .run(&requested(), |case| {
            let text = spell(&root, &case);
            let absolute = if text.starts_with('/') {
                PathBuf::from(&text)
            } else {
                root.join(&text)
            };
            let real = std::fs::canonicalize(&absolute);
            match scope.resolve(&text) {
                Ok(scoped) => {
                    prop_assert_eq!(scoped.requested(), text.as_str());
                    if let Some(path) = scoped.canonical() {
                        prop_assert!(path.starts_with(&root), "{text} -> {}", path.display());
                        prop_assert!(!hidden_below(&root, path), "{text} -> {}", path.display());
                        prop_assert_eq!(path, real.as_deref().unwrap());
                        prop_assert_eq!(path, std::fs::canonicalize(path).unwrap());
                    } else {
                        // Nothing to open: the path does not resolve, and as
                        // written it is under the root.
                        prop_assert!(real.is_err(), "{text}");
                        prop_assert!(absolute.starts_with(&root), "{text}");
                    }
                }
                Err(outside) => {
                    prop_assert_eq!(outside.0, text.clone());
                    // Denied only when the reference rule denies.
                    let checked = real.unwrap_or(absolute);
                    prop_assert!(!admits(&root, &checked), "{text}");
                }
            }
            let gate = scope.check_paths(&json!({ "file_path": text }));
            prop_assert_eq!(
                gate.is_ok(),
                text.is_empty() || scope.resolve(&text).is_ok()
            );
            Ok(())
        })
        .unwrap();
}

#[test]
fn known_paths_should_resolve_as_the_reference_scope_does() {
    let base = tempfile::tempdir().unwrap();
    let root = tree(&std::fs::canonicalize(base.path()).unwrap());
    let scope = ReadScope::new(&root).unwrap();
    let inside = |text: &str| {
        scope
            .resolve(text)
            .ok()
            .and_then(|s| s.canonical().map(Path::to_path_buf))
    };
    assert_eq!(inside("a/file.txt"), Some(root.join("a/file.txt")));
    assert_eq!(inside("link_file"), Some(root.join("a/file.txt")));
    assert_eq!(inside("link_in/b"), Some(root.join("a/b")));
    assert_eq!(inside("a/up/a/file.txt"), Some(root.join("a/file.txt")));
    assert_eq!(inside("../root/a"), Some(root.join("a")));
    assert_eq!(inside(""), Some(root.clone()));
    for denied in [
        "link_out",
        "link_out/secret.txt",
        "link_out_file",
        "link_hidden/file.txt",
        ".hidden",
        "a/.env",
        "..",
        "a/up/..",
        "/etc",
    ] {
        assert!(scope.resolve(denied).is_err(), "{denied}");
    }
    for unresolved in [
        "missing",
        "dangling",
        "a/loop",
        "../root/missing",
        "../missing",
    ] {
        let scoped = scope.resolve(unresolved).unwrap();
        assert_eq!(scoped.canonical(), None, "{unresolved}");
    }
    assert!(scope.resolve(".missing").is_err());
}

#[test]
fn check_paths_should_test_both_keys_and_skip_empty_strings() {
    let base = tempfile::tempdir().unwrap();
    let root = tree(&std::fs::canonicalize(base.path()).unwrap());
    let scope = ReadScope::new(&root).unwrap();
    assert!(scope.check_paths(&json!({})).is_ok());
    assert!(
        scope
            .check_paths(&json!({"file_path": "", "path": 3}))
            .is_ok()
    );
    let error = scope
        .check_paths(&json!({"file_path": "a/file.txt", "path": "link_out"}))
        .unwrap_err();
    assert_eq!(
        error.to_string(),
        "Permission denied: read outside the scan scope is not allowed: link_out"
    );
}

proptest! {
    #[test]
    fn admits_should_imply_containment(names in prop::collection::vec(prop::sample::select(NAMES), 0..6)) {
        let root = Path::new("/scan/root");
        let path = root.join(names.join("/"));
        let other = Path::new("/scan").join(names.join("/"));
        for candidate in [&path, &other] {
            if admits(root, candidate) {
                prop_assert!(candidate.starts_with(root));
                prop_assert!(!hidden_below(root, candidate));
            }
        }
    }
}
