import gzip

import pytest

from pager.detect import detect
from pager.source import Source


def kind(tmp_path, name, content, **kw):
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    source = Source(str(path))
    if not kw.pop("named", True):
        source.path = None
    found = detect(source, **kw)
    return found.lang if found.name == "code" else found.name


@pytest.mark.parametrize(
    "name,want",
    [("a.md", "markdown"), ("a.org", "org"), ("a.py", "python"), ("Makefile", "make"), ("a.toml", "toml"), ("a.dot", "dot"),
     ("CMakeLists.txt", "cmake"), ("a.f90", "fortran"), ("a.txt", "text"), ("unknown.zzz", "text")],
)  # fmt: skip
def test_by_name(tmp_path, name, want):
    assert kind(tmp_path, name, "some words\n") == want


@pytest.mark.parametrize(
    "content,want",
    [
        ("#!/usr/bin/env python3\nprint()\n", "python"),
        ("#!/bin/sh -e\nls\n", "bash"),
        ("# -*- mode: org -*-\n", "org"),
        ("x\n# vim: set ft=ruby :\n", "ruby"),
        ("#+title: Hi\n\n* One\n", "org"),
        ("# Title\n\nSee [this](that) and **bold**.\n\n- a\n", "markdown"),
        ("# just a comment\nvalue = 1\n# another\n", "text"),
        ('{"a": [1, 2]}', "json"),
        ("diff --git a/x b/x\n--- a/x\n+++ b/x\n", "diff"),
        ("digraph G { a -> b }", "dot"),
        ("@startuml\nA -> B\n@enduml\n", "plantuml"),
        ("sequenceDiagram\n A->>B: hi\n", "mermaid"),
        ("\\documentclass{article}\n", "latex"),
        ("<!DOCTYPE html><html></html>", "html"),
        ('<?xml version="1.0"?><svg width="1"/>', "svg"),
        (b"\x89PNG\r\n\x1a\n\0\0", "image"),
        (b"%PDF-1.5\n\xff\0", "pdf"),
        (b"\x7fELF\0\0", "binary"),
        ("\x1b[31mred\x1b[m\n", "ansi"),
        ("N\x08NA\x08A\n", "ansi"),
        ("commit 1234\nAuthor: A\n\n    message\n", "text"),
        ("", "text"),
    ],
)
def test_by_content(tmp_path, content, want):
    assert kind(tmp_path, "input", content, named=False) == want


def test_override_and_patterns(tmp_path):
    assert kind(tmp_path, "a.md", "x", override="python") == "python"
    assert kind(tmp_path, "a.md", "x", override="emacs-lisp") == "elisp"
    assert kind(tmp_path, "a.foo", "x", patterns={"*.foo": "yaml"}) == "yaml"


def test_compressed(tmp_path):
    assert kind(tmp_path, "a.py.gz", gzip.compress(b"x = 1\n")) == "python"
    source = Source(str(tmp_path / "a.py.gz"))
    assert source.text() == "x = 1\n"
