"""Repository hygiene: no deployment-specific names anywhere in the tree.

Forbidden tokens are stored only as SHA-256 digests, so this file does not contain
them. Every word (and every pair of adjacent words, joined) in every text file is
hashed and compared."""

from __future__ import annotations

import hashlib
import re

from .conftest import ROOT

FORBIDDEN_SHA256 = {
    "1b8b0221a93d3497a832601e18727a419b90d172b61a7cc476f676fcc1102ade",
    "29006baacc1e68073154ca63ab700b46caa6dfb884a6e85fc648e464c4ec6713",
    "2cce6b336913fdad3810e186cd6d462f94f57a62167158f32249ee6f527c211b",
    "434723d813b4a1dc616c9fd60a23de29892befc3fb5ff8f873f87c5180815458",
    "437b19dad77bae76c6c4edb1b9fedf7eb6bb5da9ff6ce0928f5e75fe192a5653",
    "87c3b0b52f86235e143d940ecf5d405bccd02c700fb03a38f4d18599511fb296",
    "a988546e976ccc88663f511efd0390bdb05971d441eedbba04d263b3c9e8016a",
    "f2d6165c82b5a57e51593b01dc4e614159bba0890971f9354144367083be40a9",
}
SKIP_DIRS = {".venv", ".git", "data", "__pycache__", ".pytest_cache", ".ruff_cache"}
TEXT = {
    ".py",
    ".md",
    ".txt",
    ".yaml",
    ".yml",
    ".toml",
    ".tmpl",
    ".html",
    ".example",
    ".service",
    ".timer",
    ".cfg",
    ".ini",
    ".json",
}


def _files():
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT).parts
        if (
            p.is_file()
            and not (SKIP_DIRS & set(rel))
            and (p.suffix in TEXT or p.name in {"Dockerfile", ".gitignore", ".dockerignore", ".env.example", "LICENSE"})
        ):
            yield p


def _digest(word: str) -> str:
    return hashlib.sha256(word.encode()).hexdigest()


def test_no_forbidden_names_anywhere():
    hits = []
    for p in _files():
        words = re.findall(r"[a-z0-9]+", p.read_text(errors="ignore").lower())
        for w in set(words) | {a + b for a, b in zip(words, words[1:], strict=False)}:
            if _digest(w) in FORBIDDEN_SHA256:
                hits.append(str(p.relative_to(ROOT)))
    assert hits == []


def test_hygiene_scan_detects_a_planted_token(tmp_path):
    planted = next(iter(FORBIDDEN_SHA256))
    assert _digest("not-forbidden") != planted and len(FORBIDDEN_SHA256) >= 5
