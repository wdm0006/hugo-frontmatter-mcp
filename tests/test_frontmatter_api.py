import os
import pathlib
import sys
import tempfile

if sys.version_info >= (3, 11):
    import tomllib
else:  # Python 3.10
    import tomli as tomllib

import frontmatter
import pytest
import yaml

import hugo_frontmatter_mcp
from hugo_frontmatter_mcp import (
    add_image,
    add_tag,
    find_posts_by_tag,
    get_field,
    get_frontmatter,
    list_tags_in_directory,
    main,
    remove_image,
    remove_tag,
    rename_tag_in_directory,
    set_date,
    set_description,
    set_draft_status,
    set_publish_date,
    set_title,
    validate_date_formats,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _create_md(fm: dict, content: str = "Sample content.") -> str:
    """Create a temp .md file with the given frontmatter dict. Returns abs path."""
    f = tempfile.NamedTemporaryFile(delete=False, suffix=".md", mode="w")
    post = frontmatter.Post(content, **fm)
    frontmatter.dump(post, f.name)
    f.close()
    return f.name


def _create_md_dir(posts: list[tuple[dict, str]]) -> str:
    """Create a temp directory containing multiple .md files.
    *posts* is a list of (frontmatter_dict, body_text).
    Returns the absolute directory path.
    """
    d = tempfile.mkdtemp()
    for i, (fm, body) in enumerate(posts):
        path = os.path.join(d, f"post{i}.md")
        post = frontmatter.Post(body, **fm)
        frontmatter.dump(post, path)
    return d


# ---------------------------------------------------------------------------
# get_frontmatter / get_field
# ---------------------------------------------------------------------------


class TestGetFrontmatter:
    def test_basic(self):
        p = _create_md({"title": "Hello", "tags": ["a", "b"]})
        try:
            r = get_frontmatter(p)
            assert r["frontmatter"]["title"] == "Hello"
            assert r["frontmatter"]["tags"] == ["a", "b"]
        finally:
            os.unlink(p)

    def test_relative_path_error(self):
        r = get_frontmatter("relative/path.md")
        assert "error" in r

    def test_missing_file_error(self):
        r = get_frontmatter("/tmp/nonexistent_file_abc123.md")
        assert "error" in r


class TestGetField:
    def test_existing_field(self):
        p = _create_md({"title": "T", "draft": True})
        try:
            r = get_field(p, "draft")
            assert r["exists"] is True
            assert r["value"] is True
        finally:
            os.unlink(p)

    def test_missing_field(self):
        p = _create_md({"title": "T"})
        try:
            r = get_field(p, "nonexistent")
            assert r["exists"] is False
            assert r["value"] is None
        finally:
            os.unlink(p)


# ---------------------------------------------------------------------------
# Setters
# ---------------------------------------------------------------------------


class TestSetTitle:
    @pytest.mark.parametrize("suffix", [b"\nbody\n", b"\n\n\nbody  \n---\nlast", b"\n", b""])
    def test_preserves_body_bytes(self, tmp_path, suffix):
        path = tmp_path / "post.md"
        original = b"---\ntitle: Old\n---" + suffix
        path.write_bytes(original)

        assert "error" not in set_title(str(path), "Old")
        assert path.read_bytes() == original

    def test_preserves_crlf_across_edits(self, tmp_path):
        path = tmp_path / "post.md"
        body = b"line 1\r\nline 2\r\n"
        path.write_bytes(b"---\r\ntitle: Old\r\n---\r\n" + body)

        assert "error" not in set_title(str(path), "New")
        assert path.read_bytes() == b"---\r\ntitle: New\r\n---\r\n" + body
        assert "error" not in add_tag(str(path), "tag")
        assert path.read_bytes() == b"---\r\ntitle: New\r\ntags:\r\n- tag\r\n---\r\n" + body

    def test_adds_frontmatter_to_plain_markdown(self, tmp_path):
        path = tmp_path / "post.md"
        path.write_bytes(b"Text\n---\nMore text")
        assert "error" not in set_title(str(path), "New")
        assert frontmatter.load(path).content == "Text\n---\nMore text"

    def test_set_title(self):
        p = _create_md({"title": "Old"})
        try:
            r = set_title(p, "New")
            assert r["new_value"] == "New"
            assert get_frontmatter(p)["frontmatter"]["title"] == "New"
        finally:
            os.unlink(p)

    def test_preserves_frontmatter_key_order(self, tmp_path: pathlib.Path):
        post_path = tmp_path / "post.md"
        post_path.write_text(
            """---
title: My Post
date: '2024-01-15'
draft: false
tags: [python, hugo]
description: Hello
---
Sample content.
"""
        )

        set_title(str(post_path), "My New Post")

        raw_post = post_path.read_text()
        assert "title: My New Post" in raw_post
        frontmatter_lines = raw_post.split("---", 2)[1].strip().splitlines()
        top_level_keys = [line.split(":", 1)[0] for line in frontmatter_lines if ":" in line and not line[0].isspace()]
        assert top_level_keys == [
            "title",
            "date",
            "draft",
            "tags",
            "description",
        ]

    def test_wrong_type(self):
        p = _create_md({"title": "Old"})
        try:
            r = set_title(p, 123)  # type: ignore[arg-type]
            assert "error" in r
        finally:
            os.unlink(p)


class TestSetDate:
    def test_set_date(self):
        p = _create_md({"date": "2024-01-01"})
        try:
            r = set_date(p, "2025-06-15")
            assert r["new_value"] == "2025-06-15"
            assert "warning" not in r
        finally:
            os.unlink(p)

    def test_warns_for_invalid_format_after_writing(self):
        p = _create_md({"date": "2024-01-01"})
        try:
            r = set_date(p, "Jan 5 2024")
            assert r["warning"] == "Value 'Jan 5 2024' does not match the expected date format %Y-%m-%d."
            assert get_frontmatter(p)["frontmatter"]["date"] == "Jan 5 2024"
        finally:
            os.unlink(p)

    def test_wrong_type_is_rejected_without_a_warning(self):
        p = _create_md({"date": "2024-01-01"})
        try:
            r = set_date(p, 20240101)  # type: ignore[arg-type]
            assert "error" in r
            assert "warning" not in r
            assert get_frontmatter(p)["frontmatter"]["date"] == "2024-01-01"
        finally:
            os.unlink(p)

    def test_other_setters_never_warn(self):
        p = _create_md({})
        try:
            assert "warning" not in set_title(p, "Jan 5 2024")
            assert "warning" not in set_description(p, "not a date")
        finally:
            os.unlink(p)


class TestSetPublishDate:
    def test_set_publish_date(self):
        p = _create_md({})
        try:
            r = set_publish_date(p, "2025-07-01")
            assert r["new_value"] == "2025-07-01"
            assert "warning" not in r
            assert get_frontmatter(p)["frontmatter"]["publishDate"] == "2025-07-01"
        finally:
            os.unlink(p)

    def test_warns_for_invalid_format_after_writing(self):
        p = _create_md({})
        try:
            r = set_publish_date(p, "20204-01-01")
            assert r["warning"] == "Value '20204-01-01' does not match the expected date format %Y-%m-%d."
            assert get_frontmatter(p)["frontmatter"]["publishDate"] == "20204-01-01"
        finally:
            os.unlink(p)


class TestSetDescription:
    def test_set_description(self):
        p = _create_md({})
        try:
            r = set_description(p, "A short description")
            assert r["new_value"] == "A short description"
        finally:
            os.unlink(p)


class TestSetDraftStatus:
    def test_set_draft_true(self):
        p = _create_md({"draft": False})
        try:
            r = set_draft_status(p, True)
            assert r["new_value"] is True
        finally:
            os.unlink(p)

    def test_wrong_type(self):
        p = _create_md({})
        try:
            r = set_draft_status(p, "yes")  # type: ignore[arg-type]
            assert "error" in r
        finally:
            os.unlink(p)


# ---------------------------------------------------------------------------
# Tags
# ---------------------------------------------------------------------------


class TestAddTag:
    def test_add_new_tag(self):
        p = _create_md({"tags": ["python"]})
        try:
            r = add_tag(p, "mcp")
            assert "added" in r.get("message", "").lower() or "mcp" in r.get("message", "")
            fm = get_frontmatter(p)["frontmatter"]
            assert "mcp" in fm["tags"]
        finally:
            os.unlink(p)

    def test_add_duplicate_tag(self):
        p = _create_md({"tags": ["python"]})
        try:
            r = add_tag(p, "python")
            assert "already exists" in r.get("message", "").lower()
        finally:
            os.unlink(p)

    def test_add_tag_creates_list(self):
        p = _create_md({})
        try:
            add_tag(p, "new")
            fm = get_frontmatter(p)["frontmatter"]
            assert "new" in fm["tags"]
        finally:
            os.unlink(p)

    def test_empty_tag_error(self):
        p = _create_md({"tags": []})
        try:
            r = add_tag(p, "")
            assert "error" in r
        finally:
            os.unlink(p)


class TestRemoveTag:
    def test_remove_existing(self):
        p = _create_md({"tags": ["a", "b", "c"]})
        try:
            remove_tag(p, "b")
            fm = get_frontmatter(p)["frontmatter"]
            assert "b" not in fm["tags"]
            assert len(fm["tags"]) == 2
        finally:
            os.unlink(p)

    def test_remove_nonexistent(self):
        p = _create_md({"tags": ["a"]})
        try:
            r = remove_tag(p, "z")
            assert "not found" in r.get("message", "").lower()
        finally:
            os.unlink(p)


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------


class TestAddImage:
    def test_add_image(self):
        p = _create_md({"images": ["/img/a.png"]})
        try:
            add_image(p, "/img/b.png")
            fm = get_frontmatter(p)["frontmatter"]
            assert "/img/b.png" in fm["images"]
        finally:
            os.unlink(p)

    def test_empty_image_error(self):
        p = _create_md({})
        try:
            r = add_image(p, "")
            assert "error" in r
        finally:
            os.unlink(p)


class TestRemoveImage:
    def test_remove_image(self):
        p = _create_md({"images": ["/img/a.png", "/img/b.png"]})
        try:
            remove_image(p, "/img/a.png")
            fm = get_frontmatter(p)["frontmatter"]
            assert "/img/a.png" not in fm["images"]
        finally:
            os.unlink(p)


# ---------------------------------------------------------------------------
# Batch / directory operations
# ---------------------------------------------------------------------------


class TestListTagsInDirectory:
    def test_counts_tags(self):
        d = _create_md_dir(
            [
                ({"tags": ["python", "mcp"]}, "post 1"),
                ({"tags": ["python", "ai"]}, "post 2"),
                ({"tags": ["mcp"]}, "post 3"),
                ({"tags": []}, "post 4"),
            ]
        )
        try:
            r = list_tags_in_directory(d)
            assert r["files_processed"] == 4
            assert r["files_with_tags"] == 4
            assert r["tag_counts"]["python"] == 2
            assert r["tag_counts"]["mcp"] == 2
            assert r["tag_counts"]["ai"] == 1
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_relative_path_error(self):
        r = list_tags_in_directory("relative/dir")
        assert "error" in r

    def test_counts_bare_string_tag(self):
        d = _create_md_dir([({"tags": "python"}, "post")])
        try:
            r = list_tags_in_directory(d)
            assert r["files_with_tags"] == 1
            assert r["tag_counts"] == {"python": 1}
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_counts_comma_separated_bare_string_tags(self):
        d = _create_md_dir([({"tags": "tech, python"}, "post")])
        try:
            r = list_tags_in_directory(d)
            assert r["files_with_tags"] == 1
            assert r["tag_counts"] == {"tech": 1, "python": 1}
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_reports_non_string_tags_in_list(self):
        d = _create_md_dir([({"tags": [123, "python"]}, "post")])
        try:
            r = list_tags_in_directory(d)
            # String tags still count...
            assert r["tag_counts"] == {"python": 1}
            # ...and the non-string tag is reported instead of silently skipped.
            assert len(r["errors"]) == 1
            assert "non-string" in r["errors"][0]["error"]
            assert r["errors"][0]["file_path"] == os.path.join(d, "post0.md")
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_missing_dir_error(self):
        r = list_tags_in_directory("/tmp/nonexistent_dir_abc123")
        assert "error" in r

    def test_reports_malformed_files(self):
        d = _create_md_dir(
            [
                ({"tags": ["python"]}, "valid post"),
            ]
        )
        bad = os.path.join(d, "broken.md")
        with open(bad, "w") as handle:
            handle.write("---\ntags: [unclosed\ntitle: broken\n---\nbody\n")
        try:
            r = list_tags_in_directory(d)
            # Valid file is still counted correctly.
            assert r["tag_counts"]["python"] == 1
            # The malformed file is reported rather than silently skipped.
            assert len(r["errors"]) == 1
            assert r["errors"][0]["file_path"] == bad
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)


class TestFindPostsByTag:
    def test_finds_matching_posts(self):
        d = _create_md_dir(
            [
                ({"tags": ["python"]}, "p1"),
                ({"tags": ["rust"]}, "p2"),
                ({"tags": ["python", "rust"]}, "p3"),
            ]
        )
        try:
            r = find_posts_by_tag(d, "python")
            assert len(r["matching_files"]) == 2
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_no_matches(self):
        d = _create_md_dir(
            [
                ({"tags": ["a"]}, "p"),
            ]
        )
        try:
            r = find_posts_by_tag(d, "nonexistent")
            assert len(r["matching_files"]) == 0
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_finds_post_with_bare_string_tag(self):
        d = _create_md_dir([({"tags": "python"}, "post")])
        try:
            r = find_posts_by_tag(d, "python")
            assert r["matching_files"] == [os.path.join(d, "post0.md")]
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_finds_tag_within_comma_separated_bare_string(self):
        d = _create_md_dir([({"tags": "tech, python"}, "post")])
        try:
            r = find_posts_by_tag(d, "python")
            assert r["matching_files"] == [os.path.join(d, "post0.md")]
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_reports_malformed_files(self):
        d = _create_md_dir(
            [
                ({"tags": ["python"]}, "valid post"),
            ]
        )
        bad = os.path.join(d, "broken.md")
        with open(bad, "w") as handle:
            handle.write("---\ntags: [unclosed\ntitle: broken\n---\nbody\n")
        try:
            r = find_posts_by_tag(d, "python")
            # Valid matching file is still found.
            assert len(r["matching_files"]) == 1
            # The malformed file is reported rather than silently skipped.
            assert len(r["errors"]) == 1
            assert r["errors"][0]["file_path"] == bad
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)


class TestRenameTagInDirectory:
    def test_renames_tag(self):
        d = _create_md_dir(
            [
                ({"tags": ["old", "keep"]}, "p1"),
                ({"tags": ["old"]}, "p2"),
                ({"tags": ["other"]}, "p3"),
            ]
        )
        try:
            r = rename_tag_in_directory(d, "old", "new")
            assert len(r["modified_files"]) == 2

            # Verify the files were actually modified
            for md in pathlib.Path(d).glob("*.md"):
                post = frontmatter.load(str(md))
                tags = post.metadata.get("tags", [])
                assert "old" not in tags
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_skips_symlinks(self, tmp_path):
        content_dir = tmp_path / "content"
        content_dir.mkdir()
        outside = tmp_path / "outside.md"
        frontmatter.dump(frontmatter.Post("outside", tags=["old"]), str(outside))
        outside_bytes = outside.read_bytes()

        frontmatter.dump(frontmatter.Post("inside", tags=["old"]), str(content_dir / "post.md"))
        (content_dir / "linked.md").symlink_to(outside)

        result = rename_tag_in_directory(str(content_dir), "old", "new")

        assert result["modified_files"] == [str(content_dir / "post.md")]
        assert outside.read_bytes() == outside_bytes
        symlink_errors = [e for e in result["errors"] if e["file_path"] == str(content_dir / "linked.md")]
        assert len(symlink_errors) == 1
        assert "symlink" in symlink_errors[0]["error"].lower()
        assert frontmatter.load(str(content_dir / "post.md")).metadata["tags"] == ["new"]

    def test_same_tag_noop(self):
        d = _create_md_dir([({"tags": ["a"]}, "p")])
        try:
            r = rename_tag_in_directory(d, "a", "a")
            assert "same" in r.get("message", "").lower()
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_renames_simple_bare_string_tag(self):
        d = _create_md_dir([({"tags": "old"}, "p1")])
        try:
            r = rename_tag_in_directory(d, "old", "new")
            assert r["modified_files"] == [os.path.join(d, "post0.md")]
            post = frontmatter.load(os.path.join(d, "post0.md"))
            assert post.metadata["tags"] == ["new"]
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_renames_comma_separated_bare_string_tags(self):
        # Previously silent: the fuzzy prefilter matched but the exact-equality
        # rename never fired, so "tech, python" was never touched.
        d = _create_md_dir([({"tags": "tech, python"}, "p1")])
        try:
            r = rename_tag_in_directory(d, "tech", "development")
            assert r["modified_files"] == [os.path.join(d, "post0.md")]
            post = frontmatter.load(os.path.join(d, "post0.md"))
            # New tag is appended after the remaining tags, matching the
            # list-valued rename behavior.
            assert post.metadata["tags"] == ["python", "development"]
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_comma_separated_rename_targets_only_requested_tag(self):
        d = _create_md_dir([({"tags": "tech, python"}, "p1")])
        try:
            r = rename_tag_in_directory(d, "python", "code")
            assert r["modified_files"] == [os.path.join(d, "post0.md")]
            post = frontmatter.load(os.path.join(d, "post0.md"))
            assert post.metadata["tags"] == ["tech", "code"]
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_dry_run_reports_without_writing(self):
        d = _create_md_dir([({"tags": ["old"]}, "p1"), ({"tags": ["keep"]}, "p2")])
        try:
            before = {f.name: f.read_bytes() for f in pathlib.Path(d).glob("*.md")}

            r = rename_tag_in_directory(d, "old", "new", dry_run=True)

            assert r["dry_run"] is True
            assert r["modified_files"] == [os.path.join(d, "post0.md")]
            after = {f.name: f.read_bytes() for f in pathlib.Path(d).glob("*.md")}
            assert after == before

            # The real rename still applies afterwards.
            r2 = rename_tag_in_directory(d, "old", "new")
            assert r2["dry_run"] is False
            assert r2["modified_files"] == [os.path.join(d, "post0.md")]
            post = frontmatter.load(os.path.join(d, "post0.md"))
            assert post.metadata["tags"] == ["new"]
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_reports_malformed_tags_type_instead_of_silent_skip(self):
        d = _create_md_dir([({"tags": 42}, "p1")])
        try:
            r = rename_tag_in_directory(d, "old", "new")
            assert r["modified_files"] == []
            assert len(r["errors"]) == 1
            assert "not a list or string" in r["errors"][0]["error"]
            assert r["errors"][0]["file_path"] == os.path.join(d, "post0.md")
            # The file is untouched.
            post = frontmatter.load(os.path.join(d, "post0.md"))
            assert post.metadata["tags"] == 42
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_files_without_tags_are_not_errors(self):
        d = _create_md_dir([({"title": "no tags"}, "p1"), ({"tags": ["old"]}, "p2")])
        try:
            r = rename_tag_in_directory(d, "old", "new")
            assert r["modified_files"] == [os.path.join(d, "post1.md")]
            assert r["errors"] == []
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)


class TestValidateDateFormats:
    def test_native_yaml_date(self, tmp_path):
        (tmp_path / "post.md").write_text("---\ndate: 2025-06-15\n---\n")

        result = validate_date_formats(str(tmp_path))

        assert result["files_with_field"] == 1
        assert result["invalid_date_entries"] == []

    def test_valid_dates(self):
        d = _create_md_dir(
            [
                ({"date": "2025-01-15"}, "p1"),
                ({"date": "2024-12-31"}, "p2"),
            ]
        )
        try:
            r = validate_date_formats(d)
            assert r["files_with_field"] == 2
            assert len(r["invalid_date_entries"]) == 0
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_invalid_date_format(self):
        d = _create_md_dir(
            [
                ({"date": "Jan 15, 2025"}, "p1"),
                ({"date": "2025-01-15"}, "p2"),
            ]
        )
        try:
            r = validate_date_formats(d)
            assert len(r["invalid_date_entries"]) == 1
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_missing_date_field(self):
        d = _create_md_dir(
            [
                ({"title": "no date here"}, "p1"),
            ]
        )
        try:
            r = validate_date_formats(d)
            assert r["files_with_field"] == 0
            assert len(r["invalid_date_entries"]) == 0
        finally:
            for f in pathlib.Path(d).glob("*.md"):
                f.unlink()
            os.rmdir(d)

    def test_relative_path_error(self):
        r = validate_date_formats("relative/dir")
        assert "error" in r


# ---------------------------------------------------------------------------
# Entry point (stdio transport keeps stdout reserved for JSON-RPC)
# ---------------------------------------------------------------------------


class TestScriptHeaderParity:
    """The PEP 723 header and pyproject must declare the same dependencies.

    `uv run hugo_frontmatter_mcp.py` resolves dependencies from the inline
    header, while pip/uvx installs resolve from pyproject — a drift between
    them means the two entry points run different dependency sets.
    """

    def test_pep723_dependencies_match_pyproject(self):
        module_path = pathlib.Path(hugo_frontmatter_mcp.__file__).resolve()
        lines = module_path.read_text().splitlines()

        start = lines.index("# /// script")
        end = lines.index("# ///", start + 1)
        header = "\n".join(line.removeprefix("# ").removeprefix("#") for line in lines[start + 1 : end])
        header_deps = tomllib.loads(header)["dependencies"]

        pyproject = tomllib.loads((module_path.parent / "pyproject.toml").read_text())
        pyproject_deps = pyproject["project"]["dependencies"]

        assert header_deps
        assert sorted(header_deps) == sorted(pyproject_deps)


class TestMain:
    def test_startup_message_goes_to_stderr(self, monkeypatch, capsys):
        monkeypatch.setattr(hugo_frontmatter_mcp.mcp_server, "run", lambda: None)
        main()
        captured = capsys.readouterr()
        assert captured.out == ""
        # Exact text: the banner is documented operator feedback, not an
        # implementation detail (mutation testing flagged weak matching here).
        assert captured.err == "Starting Hugo Frontmatter MCP server. Expects absolute paths.\n"


# ---------------------------------------------------------------------------
# Result-contract hardening
#
# Every error result carries an "error" message that names the offending
# path, plus a "file_path" key; every success result echoes the inputs it
# acted on. These tests pin that contract exactly so silent mutations of
# dict keys or interpolated exception text fail loudly.
# ---------------------------------------------------------------------------


class TestLoadPostErrorContract:
    """_load_post error dicts carry error + file_path with the real cause."""

    def test_relative_path_error_names_the_path(self):
        r = get_frontmatter("relative/path.md")
        assert r == {"error": "Path must be absolute: relative/path.md", "file_path": "relative/path.md"}

    def test_missing_file_error_names_the_path(self):
        r = get_frontmatter("/tmp/nonexistent_file_abc123.md")
        assert r == {
            "error": "File not found: /tmp/nonexistent_file_abc123.md",
            "file_path": "/tmp/nonexistent_file_abc123.md",
        }

    def test_yaml_parse_error_embeds_the_parser_message(self, tmp_path: pathlib.Path):
        p = tmp_path / "bad.md"
        p.write_text("---\ntitle: [unclosed\n---\nbody\n")
        with pytest.raises(yaml.YAMLError) as excinfo:
            frontmatter.load(p)
        r = get_frontmatter(str(p))
        assert r["error"] == f"YAML parsing error in frontmatter: {excinfo.value}"
        assert r["file_path"] == str(p)

    def test_generic_load_failure_embeds_the_exception(self, monkeypatch):
        p = _create_md({"title": "T"})
        try:

            def boom(*args, **kwargs):
                raise RuntimeError("boom")

            monkeypatch.setattr(hugo_frontmatter_mcp.frontmatter, "load", boom)
            r = get_frontmatter(p)
            assert r == {"error": "Failed to load or parse file: boom", "file_path": p}
        finally:
            os.unlink(p)

    def test_file_not_found_during_load(self, monkeypatch):
        p = _create_md({"title": "T"})
        try:

            def gone(*args, **kwargs):
                raise FileNotFoundError(p)

            monkeypatch.setattr(hugo_frontmatter_mcp.frontmatter, "load", gone)
            r = get_frontmatter(p)
            assert r == {"error": f"File not found during load: {p}", "file_path": p}
        finally:
            os.unlink(p)

    def test_none_post_guard(self, monkeypatch):
        p = _create_md({"title": "T"})
        try:
            monkeypatch.setattr(hugo_frontmatter_mcp, "_load_post", lambda path: (None, None))
            r = get_frontmatter(p)
            assert r == {"error": "Unknown error loading post", "file_path": p}
        finally:
            os.unlink(p)


class TestSavePostErrorContract:
    """_save_post failure dicts report the write failure with its cause."""

    def test_relative_path_error_names_the_path(self):
        post = frontmatter.loads("---\ntitle: T\n---\nbody\n")
        r = hugo_frontmatter_mcp._save_post("relative/path.md", post)
        assert r == {
            "error": "Path for saving must be absolute: relative/path.md",
            "file_path": "relative/path.md",
        }

    def test_ioerror_on_serialize_is_reported(self, monkeypatch):
        p = _create_md({"title": "T"})
        try:

            def disk_full(*args, **kwargs):
                raise IOError("disk full")

            monkeypatch.setattr(hugo_frontmatter_mcp.frontmatter, "dumps", disk_full)
            r = set_title(p, "New Title")
            assert r["error"] == "Failed to write file: disk full"
            assert r["file_path"] == p
        finally:
            os.unlink(p)

    def test_generic_save_error_is_reported(self, monkeypatch):
        p = _create_md({"title": "T"})
        try:

            def kaboom(*args, **kwargs):
                raise RuntimeError("kaboom")

            monkeypatch.setattr(hugo_frontmatter_mcp.frontmatter, "dumps", kaboom)
            r = set_title(p, "New Title")
            assert r["error"] == "An unexpected error occurred while saving: kaboom"
            assert r["file_path"] == p
        finally:
            os.unlink(p)


class TestModifyListFieldContract:
    """add/remove results and errors echo the full acted-on contract."""

    def test_scalar_string_tags_are_coerced_to_a_list(self):
        p = _create_md({"tags": "tech"})
        try:
            r = add_tag(p, "python")
            assert "added" in r["message"]
            fm = get_frontmatter(p)["frontmatter"]
            assert fm["tags"] == ["tech", "python"]
        finally:
            os.unlink(p)

    def test_non_list_non_string_tags_are_rejected(self):
        p = _create_md({"tags": 42})
        try:
            r = add_tag(p, "python")
            assert r["error"] == "Field 'tags' exists but is not a list (type: int). Cannot modify."
            assert r["file_path"] == p
        finally:
            os.unlink(p)

    def test_invalid_action_is_rejected(self):
        p = _create_md({"tags": ["a"]})
        try:
            r = hugo_frontmatter_mcp._modify_list_field("bogus", p, "tags", "x")
            assert r == {"error": "Invalid action for _modify_list_field", "file_path": p}
        finally:
            os.unlink(p)

    def test_add_duplicate_returns_exact_result(self):
        p = _create_md({"tags": ["python"]})
        try:
            r = add_tag(p, "python")
            assert r == {
                "message": "Item 'python' already exists in 'tags'. No changes made.",
                "file_path": p,
                "tags": ["python"],
                "updated_frontmatter": {"tags": ["python"]},
            }
        finally:
            os.unlink(p)

    def test_remove_missing_returns_exact_result(self):
        p = _create_md({"tags": ["a"]})
        try:
            r = remove_tag(p, "z")
            assert r == {
                "message": "Item 'z' not found in 'tags'. No changes made.",
                "file_path": p,
                "tags": ["a"],
                "updated_frontmatter": {"tags": ["a"]},
            }
        finally:
            os.unlink(p)

    def test_add_success_returns_exact_result(self):
        p = _create_md({"tags": ["python"]})
        try:
            r = add_tag(p, "mcp")
            assert r == {
                "file_path": p,
                "field_name": "tags",
                "action": "add",
                "item_value": "mcp",
                "message": "Item 'mcp' added for field 'tags'. File saved.",
                "updated_frontmatter": {"tags": ["python", "mcp"]},
            }
        finally:
            os.unlink(p)

    def test_remove_success_returns_exact_result(self):
        p = _create_md({"tags": ["a", "b", "c"]})
        try:
            r = remove_tag(p, "b")
            assert r == {
                "file_path": p,
                "field_name": "tags",
                "action": "remove",
                "item_value": "b",
                "message": "Item 'b' removed for field 'tags'. File saved.",
                "updated_frontmatter": {"tags": ["a", "c"]},
            }
        finally:
            os.unlink(p)


class TestSetSpecificFieldContract:
    """set_* results and errors echo the full acted-on contract."""

    def test_wrong_type_error_is_exact(self):
        p = _create_md({"draft": True})
        try:
            r = set_draft_status(p, "yes")  # type: ignore[arg-type]
            assert r == {
                "error": "Value for 'draft' must be of type bool. Got str.",
                "file_path": p,
            }
        finally:
            os.unlink(p)

    def test_none_post_guard(self, monkeypatch):
        p = _create_md({"title": "T"})
        try:
            monkeypatch.setattr(hugo_frontmatter_mcp, "_load_post", lambda path: (None, None))
            r = set_title(p, "X")
            assert r == {"error": "Unknown error loading post, post object is None.", "file_path": p}
        finally:
            os.unlink(p)

    def test_success_returns_exact_result(self):
        p = _create_md({"title": "Old"})
        try:
            r = set_title(p, "New Title")
            assert r == {
                "file_path": p,
                "field_name": "title",
                "new_value": "New Title",
                "message": "Field 'title' updated and file saved successfully.",
                "updated_frontmatter": {"title": "New Title"},
            }
        finally:
            os.unlink(p)


class TestModifyListFieldPostNoneGuard:
    """The post-None guard fires when _load_post returns no post and no error."""

    def test_none_post_guard(self, monkeypatch):
        p = _create_md({"title": "T"})
        try:
            monkeypatch.setattr(hugo_frontmatter_mcp, "_load_post", lambda path: (None, None))
            r = add_tag(p, "x")
            assert r == {"error": "Unknown error loading post", "file_path": p}
        finally:
            os.unlink(p)


class TestAtomicSave:
    def _make(self, tmp_path):
        f = tmp_path / "post.md"
        f.write_text("---\ntitle: Original\nzeta: 1\nalpha: 2\n---\nBody\n", encoding="utf-8")
        return f

    def test_failed_serialization_keeps_original(self, tmp_path, monkeypatch):
        f = self._make(tmp_path)
        before = f.read_bytes()
        post = frontmatter.load(str(f))

        def boom(*a, **k):
            raise RuntimeError("serialize failed")

        monkeypatch.setattr(frontmatter, "dumps", boom)
        result = hugo_frontmatter_mcp._save_post(str(f), post)
        assert result is not None
        assert "error" in result
        assert f.read_bytes() == before
        assert list(tmp_path.glob("*.tmp")) == []

    def test_failed_replace_keeps_original_and_cleans_temp(self, tmp_path, monkeypatch):
        f = self._make(tmp_path)
        before = f.read_bytes()
        post = frontmatter.load(str(f))
        post.metadata["title"] = "Changed"

        def boom(src, dst):
            raise OSError("disk full")

        monkeypatch.setattr(hugo_frontmatter_mcp.os, "replace", boom)
        result = hugo_frontmatter_mcp._save_post(str(f), post)
        assert result is not None
        assert "Failed to write file" in result["error"]
        assert f.read_bytes() == before
        assert list(tmp_path.glob("*.tmp")) == []

    def test_success_preserves_order_and_mode(self, tmp_path):
        f = self._make(tmp_path)
        f.chmod(0o644)
        post = frontmatter.load(str(f))
        post.metadata["title"] = "New"
        assert hugo_frontmatter_mcp._save_post(str(f), post) is None
        text = f.read_text(encoding="utf-8")
        assert text.index("title") < text.index("zeta") < text.index("alpha")
        assert "New" in text
        assert (f.stat().st_mode & 0o777) == 0o644
        assert list(tmp_path.glob("*.tmp")) == []


TOML_ERROR = "TOML frontmatter (+++) is not supported; only YAML (---) frontmatter can be read or edited"
JSON_ERROR = "JSON frontmatter is not supported; only YAML (---) frontmatter can be read or edited"
TOML_TEXT = '+++\ntitle = "A"\ndraft = true\ntags = ["x"]\n+++\nbody\n'
JSON_TEXT = '{\n  "title": "A"\n}\nbody\n'


class TestNonYamlFrontmatterRefused:
    def _file(self, tmp_path: pathlib.Path, text: str = TOML_TEXT) -> pathlib.Path:
        p = tmp_path / "post.md"
        p.write_bytes(text.encode("utf-8"))
        return p

    def test_reads_return_error(self, tmp_path: pathlib.Path):
        p = self._file(tmp_path)
        expected = {"error": TOML_ERROR, "file_path": str(p)}
        assert get_frontmatter(str(p)) == expected
        assert get_field(str(p), "title") == expected

    def test_json_block_refused(self, tmp_path: pathlib.Path):
        p = self._file(tmp_path, JSON_TEXT)
        assert get_frontmatter(str(p)) == {"error": JSON_ERROR, "file_path": str(p)}

    def test_bom_prefixed_toml_refused(self, tmp_path: pathlib.Path):
        p = self._file(tmp_path, "﻿" + TOML_TEXT)
        assert get_frontmatter(str(p)) == {"error": TOML_ERROR, "file_path": str(p)}

    @pytest.mark.parametrize(
        "call",
        [
            lambda p: set_title(p, "B"),
            lambda p: set_date(p, "2024-01-01"),
            lambda p: set_publish_date(p, "2024-01-01"),
            lambda p: set_description(p, "d"),
            lambda p: set_draft_status(p, False),
            lambda p: add_tag(p, "t"),
            lambda p: remove_tag(p, "x"),
            lambda p: add_image(p, "i.png"),
            lambda p: remove_image(p, "i.png"),
        ],
    )
    def test_writes_error_and_leave_file_byte_identical(self, tmp_path: pathlib.Path, call):
        p = self._file(tmp_path)
        before = p.read_bytes()
        assert call(str(p)) == {"error": TOML_ERROR, "file_path": str(p)}
        assert p.read_bytes() == before

    def test_batch_tools_report_file_in_errors(self, tmp_path: pathlib.Path):
        p = self._file(tmp_path)
        (tmp_path / "ok.md").write_text("---\ntitle: T\ntags: [x]\ndate: nope\n---\nb\n")
        err = {"error": TOML_ERROR, "file_path": str(p)}
        assert list_tags_in_directory(str(tmp_path))["errors"] == [err]
        assert find_posts_by_tag(str(tmp_path), "x")["errors"] == [err]
        entries = validate_date_formats(str(tmp_path))["invalid_date_entries"]
        assert {"file_path": str(p), "value": "N/A - Load Error", "error": f"File load error: {TOML_ERROR}"} in entries

    def test_rename_reports_and_does_not_modify(self, tmp_path: pathlib.Path):
        p = self._file(tmp_path)
        before = p.read_bytes()
        r = rename_tag_in_directory(str(tmp_path), "x", "y", dry_run=False)
        assert r["errors"] == [{"error": TOML_ERROR, "file_path": str(p)}]
        assert r["modified_files"] == []
        assert p.read_bytes() == before


class TestNonMarkdownFilesAreRefused:
    TOOL_CALLS = [
        lambda path: get_frontmatter(path),
        lambda path: get_field(path, "title"),
        lambda path: set_title(path, "$(touch pwned)"),
        lambda path: set_date(path, "2024-01-01"),
        lambda path: set_publish_date(path, "2024-01-01"),
        lambda path: set_description(path, "x"),
        lambda path: set_draft_status(path, True),
        lambda path: add_tag(path, "x"),
        lambda path: remove_tag(path, "x"),
        lambda path: add_image(path, "x"),
        lambda path: remove_image(path, "x"),
    ]

    @pytest.mark.parametrize("call", TOOL_CALLS)
    def test_non_markdown_file_is_untouched(self, tmp_path, call):
        target = tmp_path / ".zshrc"
        target.write_text("alias a=b\n")

        result = call(str(target))

        assert "Not a Markdown file" in result["error"]
        assert target.read_text() == "alias a=b\n"

    @pytest.mark.parametrize("call", TOOL_CALLS)
    def test_markdown_symlink_to_non_markdown_file_is_untouched(self, tmp_path, call):
        target = tmp_path / ".zshrc"
        target.write_text("alias a=b\n")
        link = tmp_path / "post.md"
        link.symlink_to(target)

        result = call(str(link))

        assert "Not a Markdown file" in result["error"]
        assert target.read_text() == "alias a=b\n"

    @pytest.mark.parametrize("name", ["post.markdown", "POST.MD", "post.mdown"])
    def test_markdown_extensions_are_accepted(self, tmp_path, name):
        target = tmp_path / name
        target.write_text("---\ntitle: old\n---\nbody\n")

        assert "error" not in set_title(str(target), "new")
        assert get_field(str(target), "title")["value"] == "new"
