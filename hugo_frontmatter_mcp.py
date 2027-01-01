#!/usr/bin/env python3
# /// script
# dependencies = [
#   "fastmcp>=3.4.5,<4.0.0",
#   "python-frontmatter",
#   "pyyaml"
# ]
# ///

import copy
import os
import pathlib
import re
import stat
import sys
import tempfile
import threading
from _thread import LockType
from collections import Counter
from datetime import date
from datetime import datetime as dt
from typing import Any, Dict, Optional, Tuple

import frontmatter  # Handles reading and writing frontmatter
from fastmcp import FastMCP
from yaml import YAMLError  # To catch parsing errors specifically

mcp_server = FastMCP("HugoFrontmatterMCP")

_EXPECTED_DATE_FORMAT = "%Y-%m-%d"
_MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".mkd", ".mdx"}
_FILE_LOCKS: Dict[str, LockType] = {}
_FILE_LOCKS_GUARD = threading.Lock()


def _file_lock(file_path: str) -> LockType:
    resolved_path = str(pathlib.Path(file_path).resolve())
    with _FILE_LOCKS_GUARD:
        return _FILE_LOCKS.setdefault(resolved_path, threading.Lock())


# --- Helper Functions ---


def _load_post(file_path_str: str) -> Tuple[Optional[frontmatter.Post], Optional[Dict[str, Any]]]:
    """Loads a post using python-frontmatter. Expects an absolute file path.
    Returns (post_object, None) on success, or (None, error_dict) on failure.
    """
    file_path = pathlib.Path(file_path_str)
    if not file_path.is_absolute():
        return None, {"error": f"Path must be absolute: {file_path_str}", "file_path": file_path_str}
    if not file_path.is_file():
        return None, {"error": f"File not found: {file_path_str}", "file_path": file_path_str}
    if not {file_path.suffix.lower(), file_path.resolve().suffix.lower()} <= _MARKDOWN_SUFFIXES:
        return None, {"error": f"Not a Markdown file: {file_path_str}", "file_path": file_path_str}
    try:
        with open(file_path, encoding="utf-8") as fh:
            head = fh.read(4).lstrip("\ufeff")
        if head.startswith("+++"):
            return None, {
                "error": "TOML frontmatter (+++) is not supported; only YAML (---) frontmatter can be read or edited",
                "file_path": file_path_str,
            }
        if head.startswith("{"):
            return None, {
                "error": "JSON frontmatter is not supported; only YAML (---) frontmatter can be read or edited",
                "file_path": file_path_str,
            }
        post = frontmatter.load(file_path)
        return post, None
    except FileNotFoundError:
        return None, {"error": f"File not found during load: {file_path_str}", "file_path": file_path_str}
    except YAMLError as e:
        return None, {"error": f"YAML parsing error in frontmatter: {str(e)}", "file_path": file_path_str}
    except Exception as e:
        return None, {"error": f"Failed to load or parse file: {str(e)}", "file_path": file_path_str}


def _serialize_post(path: pathlib.Path, post: frontmatter.Post) -> bytes:
    """Keep the original Markdown bytes when updating an existing YAML header."""
    original = path.read_bytes()
    header = re.match(rb"\A-{3,}[ \t]*(\r?\n).*?^-{3,}[ \t]*(?=\r?$)", original, re.MULTILINE | re.DOTALL)
    if not header:
        return frontmatter.dumps(post, sort_keys=False).encode("utf-8")

    # python-frontmatter normalizes whitespace in post.content, including the final newline.
    metadata_only = copy.copy(post)
    metadata_only.content = ""
    data = frontmatter.dumps(metadata_only, sort_keys=False).encode("utf-8")
    return data.replace(b"\n", header.group(1)) + original[header.end() :]


def _save_post(file_path_str: str, post: frontmatter.Post) -> Optional[Dict[str, Any]]:
    """Saves a post object back to its file. Expects an absolute file path.
    Returns None on success, or error_dict on failure.
    """
    file_path = pathlib.Path(file_path_str)
    if not file_path.is_absolute():
        return {"error": f"Path for saving must be absolute: {file_path_str}", "file_path": file_path_str}
    try:
        data = _serialize_post(file_path, post)
        target = os.path.realpath(file_path_str)
        fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(target), suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            try:
                os.chmod(tmp_path, stat.S_IMODE(os.stat(target).st_mode))
            except FileNotFoundError:
                pass
            os.replace(tmp_path, target)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return None
    except OSError as e:
        return {"error": f"Failed to write file: {str(e)}", "file_path": file_path_str}
    except Exception as e:
        return {"error": f"An unexpected error occurred while saving: {str(e)}", "file_path": file_path_str}


# --- MCP Tools (Single File Operations) ---


@mcp_server.tool()
def get_frontmatter(file_path: str) -> Dict[str, Any]:
    """Reads and returns the entire YAML frontmatter from the specified Markdown file. Expects an absolute file path."""
    post, error = _load_post(file_path)
    if error:
        return error
    if post:
        return {"file_path": file_path, "frontmatter": post.metadata}
    return {"error": "Unknown error loading post", "file_path": file_path}


@mcp_server.tool()
def get_field(file_path: str, field_name: str) -> Dict[str, Any]:
    """Retrieves the value of a specific field from the frontmatter of a file. Expects an absolute file path."""
    post, error = _load_post(file_path)
    if error:
        return error
    if post:
        if field_name in post.metadata:
            return {"file_path": file_path, "field": field_name, "value": post.metadata[field_name], "exists": True}
        else:
            return {"file_path": file_path, "field": field_name, "exists": False, "value": None}
    return {"error": "Unknown error loading post", "file_path": file_path}


def _set_specific_field(
    file_path: str, field_name: str, field_value: Any, expected_type: Optional[type] = None
) -> Dict[str, Any]:
    """Internal helper to set a specific field after type checking."""
    if expected_type is not None and not isinstance(field_value, expected_type):
        return {
            "error": f"Value for '{field_name}' must be of type {expected_type.__name__}. Got {type(field_value).__name__}.",
            "file_path": file_path,
        }

    with _file_lock(file_path):
        post, load_error = _load_post(file_path)
        if load_error:
            return load_error
        if not post:
            return {"error": "Unknown error loading post, post object is None.", "file_path": file_path}

        post.metadata[field_name] = field_value
        save_error = _save_post(file_path, post)
        if save_error:
            return save_error

        return {
            "file_path": file_path,
            "field_name": field_name,
            "new_value": field_value,
            "message": f"Field '{field_name}' updated and file saved successfully.",
            "updated_frontmatter": post.metadata,
        }


@mcp_server.tool()
def set_title(file_path: str, title: str) -> Dict[str, Any]:
    """Sets the 'title' (string) in the frontmatter. Expects an absolute file path."""
    return _set_specific_field(file_path, "title", title, str)


def _warn_on_unexpected_date_format(result: Dict[str, Any], value: str) -> Dict[str, Any]:
    """Adds a non-blocking 'warning' to a successful setter result when value isn't YYYY-MM-DD.

    The value is never rejected or altered — Hugo accepts date formats this check does not
    enumerate, so this is advisory feedback only, using the same predicate as
    validate_date_formats.
    """
    if "error" in result:
        return result
    try:
        dt.strptime(value, _EXPECTED_DATE_FORMAT)
    except ValueError:
        result["warning"] = f"Value '{value}' does not match the expected date format {_EXPECTED_DATE_FORMAT}."
    return result


@mcp_server.tool()
def set_date(file_path: str, date_value: str) -> Dict[str, Any]:
    """Sets the 'date' (string, e.g., YYYY-MM-DD) in the frontmatter. Expects an absolute file path."""
    return _warn_on_unexpected_date_format(_set_specific_field(file_path, "date", date_value, str), date_value)


@mcp_server.tool()
def set_publish_date(file_path: str, publish_date_value: str) -> Dict[str, Any]:
    """Sets the 'publishDate' (string, e.g., YYYY-MM-DD) in the frontmatter. Expects an absolute file path."""
    return _warn_on_unexpected_date_format(
        _set_specific_field(file_path, "publishDate", publish_date_value, str), publish_date_value
    )


@mcp_server.tool()
def set_description(file_path: str, description: str) -> Dict[str, Any]:
    """Sets the 'description' (string) in the frontmatter. Expects an absolute file path."""
    return _set_specific_field(file_path, "description", description, str)


@mcp_server.tool()
def set_draft_status(file_path: str, draft_status: bool) -> Dict[str, Any]:
    """Sets the 'draft' status (boolean) in the frontmatter. Expects an absolute file path."""
    return _set_specific_field(file_path, "draft", draft_status, bool)


def _modify_list_field(action: str, file_path: str, field_name: str, item_value: str) -> Dict[str, Any]:
    """Helper to add or remove an item from a list field (e.g., tags, images)."""
    with _file_lock(file_path):
        post, load_error = _load_post(file_path)
        if load_error:
            return load_error
        if not post:
            return {"error": "Unknown error loading post", "file_path": file_path}

        current_list = post.metadata.get(field_name)
        if current_list is None:
            current_list = []
        elif not isinstance(current_list, list):
            if isinstance(current_list, str):
                current_list = [current_list]
            else:
                return {
                    "error": f"Field '{field_name}' exists but is not a list (type: {type(current_list).__name__}). Cannot modify.",
                    "file_path": file_path,
                }

        made_change = False
        if action == "add":
            if item_value not in current_list:
                current_list.append(item_value)
                made_change = True
            else:
                return {
                    "message": f"Item '{item_value}' already exists in '{field_name}'. No changes made.",
                    "file_path": file_path,
                    field_name: current_list,
                    "updated_frontmatter": post.metadata,
                }
        elif action == "remove":
            if item_value in current_list:
                current_list.remove(item_value)
                made_change = True
            else:
                return {
                    "message": f"Item '{item_value}' not found in '{field_name}'. No changes made.",
                    "file_path": file_path,
                    field_name: current_list,
                    "updated_frontmatter": post.metadata,
                }
        else:
            return {"error": "Invalid action for _modify_list_field", "file_path": file_path}

        if not made_change:  # Should be caught by specific messages above, but as a safeguard.
            return {
                "message": "No effective change made.",
                "file_path": file_path,
                field_name: current_list,
                "updated_frontmatter": post.metadata,
            }

        post.metadata[field_name] = current_list
        save_error = _save_post(file_path, post)
        if save_error:
            return save_error

        action_verb = "added" if action == "add" else "removed"
        return {
            "file_path": file_path,
            "field_name": field_name,
            "action": action,
            "item_value": item_value,
            "message": f"Item '{item_value}' {action_verb} for field '{field_name}'. File saved.",
            "updated_frontmatter": post.metadata,
        }


@mcp_server.tool()
def add_tag(file_path: str, tag_to_add: str) -> Dict[str, Any]:
    """Adds a tag to the 'tags' list in the frontmatter. Expects an absolute file path."""
    if not isinstance(tag_to_add, str) or not tag_to_add.strip():
        return {"error": "Tag to add must be a non-empty string.", "file_path": file_path, "tag_to_add": tag_to_add}
    return _modify_list_field(action="add", file_path=file_path, field_name="tags", item_value=tag_to_add)


@mcp_server.tool()
def remove_tag(file_path: str, tag_to_remove: str) -> Dict[str, Any]:
    """Removes a tag from the 'tags' list in the frontmatter. Expects an absolute file path."""
    if not isinstance(tag_to_remove, str) or not tag_to_remove.strip():
        return {
            "error": "Tag to remove must be a non-empty string.",
            "file_path": file_path,
            "tag_to_remove": tag_to_remove,
        }
    return _modify_list_field(action="remove", file_path=file_path, field_name="tags", item_value=tag_to_remove)


@mcp_server.tool()
def add_image(file_path: str, image_path_to_add: str) -> Dict[str, Any]:
    """Adds an image path to the 'images' list in the frontmatter. Expects an absolute file path for the post."""
    if not isinstance(image_path_to_add, str) or not image_path_to_add.strip():
        return {
            "error": "Image path to add must be a non-empty string.",
            "file_path": file_path,
            "image_path_to_add": image_path_to_add,
        }
    return _modify_list_field(action="add", file_path=file_path, field_name="images", item_value=image_path_to_add)


@mcp_server.tool()
def remove_image(file_path: str, image_path_to_remove: str) -> Dict[str, Any]:
    """Removes an image path from the 'images' list in the frontmatter. Expects an absolute file path for the post."""
    if not isinstance(image_path_to_remove, str) or not image_path_to_remove.strip():
        return {
            "error": "Image path to remove must be a non-empty string.",
            "file_path": file_path,
            "image_path_to_remove": image_path_to_remove,
        }
    return _modify_list_field(
        action="remove", file_path=file_path, field_name="images", item_value=image_path_to_remove
    )


# --- MCP Tools (Batch Directory Operations) ---


def _tags_as_list(metadata: Dict[str, Any]) -> list:
    """Returns the 'tags' field as a list.

    A bare-string tags value is parsed as comma-separated tags so the three
    batch tools agree on semantics: "tech, python" yields ["tech", "python"].
    Non-list, non-string values yield [].
    """
    tags = metadata.get("tags")
    if isinstance(tags, list):
        return tags
    if isinstance(tags, str):
        return [tag.strip() for tag in tags.split(",") if tag.strip()]
    return []


@mcp_server.tool()
def list_tags_in_directory(directory_path_str: str, recursive: bool = True) -> Dict[str, Any]:
    """Scans .md files in a directory for 'tags' in their frontmatter and returns tag counts. Expects an absolute directory path."""
    directory_path = pathlib.Path(directory_path_str)
    if not directory_path.is_absolute():
        return {"error": f"Directory path must be absolute: {directory_path_str}", "directory_path": directory_path_str}
    if not directory_path.is_dir():
        return {"error": f"Directory not found: {directory_path_str}", "directory_path": directory_path_str}

    tag_counter: Counter[str] = Counter()
    file_pattern = "**/*.md" if recursive else "*.md"
    files_processed = 0
    files_with_tags = 0
    errors = []

    for md_file_path_obj in directory_path.glob(file_pattern):
        if md_file_path_obj.is_file():
            files_processed += 1
            post, load_error = _load_post(str(md_file_path_obj))
            if load_error:
                load_error["file_path"] = str(md_file_path_obj)
                errors.append(load_error)
                continue

            tags_value = post.metadata.get("tags") if post else None
            tags = _tags_as_list(post.metadata) if post else []
            if isinstance(tags_value, list) or tags:
                files_with_tags += 1
                for tag in tags:
                    if isinstance(tag, str):
                        tag_counter[tag] += 1
                    else:
                        errors.append(
                            {
                                "error": f"Ignored non-string tag {tag!r} (type: {type(tag).__name__}) while counting.",
                                "file_path": str(md_file_path_obj),
                            }
                        )

    return {
        "directory_path": directory_path_str,
        "recursive": recursive,
        "files_processed": files_processed,
        "files_with_tags": files_with_tags,
        "tag_counts": dict(tag_counter),
        "errors": errors,
    }


@mcp_server.tool()
def find_posts_by_tag(directory_path_str: str, tag_to_find: str, recursive: bool = True) -> Dict[str, Any]:
    """Finds all posts containing a specific tag. Expects an absolute directory path."""
    directory_path = pathlib.Path(directory_path_str)
    if not directory_path.is_absolute():
        return {"error": f"Directory path must be absolute: {directory_path_str}", "directory_path": directory_path_str}
    if not directory_path.is_dir():
        return {"error": f"Directory not found: {directory_path_str}", "directory_path": directory_path_str}
    if not isinstance(tag_to_find, str) or not tag_to_find.strip():
        return {"error": "Tag to find must be a non-empty string.", "tag_to_find": tag_to_find}

    matching_files = []
    file_pattern = "**/*.md" if recursive else "*.md"
    files_processed = 0
    errors = []

    for md_file_path_obj in directory_path.glob(file_pattern):
        if md_file_path_obj.is_file():
            files_processed += 1
            post, load_error = _load_post(str(md_file_path_obj))
            if load_error:
                load_error["file_path"] = str(md_file_path_obj)
                errors.append(load_error)
                continue

            if post and tag_to_find in _tags_as_list(post.metadata):
                matching_files.append(str(md_file_path_obj))

    return {
        "directory_path": directory_path_str,
        "tag_searched": tag_to_find,
        "recursive": recursive,
        "files_processed": files_processed,
        "matching_files": matching_files,
        "errors": errors,
    }


@mcp_server.tool()
def rename_tag_in_directory(
    directory_path_str: str, old_tag: str, new_tag: str, recursive: bool = True, dry_run: bool = False
) -> Dict[str, Any]:
    """Renames a tag in all posts within a directory. Expects absolute paths for directory and tags as non-empty strings.

    Bare-string tags are parsed as comma-separated values, so a file with
    'tags: "tech, python"' renames both tags. With dry_run=True no files are
    written; modified_files lists what would have changed.
    """
    directory_path = pathlib.Path(directory_path_str)
    if not directory_path.is_absolute():
        return {"error": f"Directory path must be absolute: {directory_path_str}"}
    if not directory_path.is_dir():
        return {"error": f"Directory not found: {directory_path_str}"}
    if not (isinstance(old_tag, str) and old_tag.strip()):
        return {"error": "Old tag must be a non-empty string.", "old_tag": old_tag}
    if not (isinstance(new_tag, str) and new_tag.strip()):
        return {"error": "New tag must be a non-empty string.", "new_tag": new_tag}
    if old_tag == new_tag:
        return {
            "message": "Old and new tags are the same. No changes will be made.",
            "old_tag": old_tag,
            "new_tag": new_tag,
        }

    modified_files_paths = []
    files_scanned = 0
    individual_errors = []
    file_pattern = "**/*.md" if recursive else "*.md"

    for md_file_path_obj in directory_path.glob(file_pattern):
        if md_file_path_obj.is_symlink():
            files_scanned += 1
            individual_errors.append(
                {
                    "error": "Skipped symlink: writing through it could modify a file outside the directory.",
                    "file_path": str(md_file_path_obj),
                }
            )
            continue
        if md_file_path_obj.is_file():
            files_scanned += 1
            with _file_lock(str(md_file_path_obj)):
                post, load_error = _load_post(str(md_file_path_obj))
                if load_error:
                    load_error["file_path"] = str(md_file_path_obj)
                    individual_errors.append(load_error)
                    continue

                if not post:
                    continue

                tags_value = post.metadata.get("tags")
                if tags_value is None:
                    continue  # No tags field: nothing to rename here.
                if not isinstance(tags_value, (list, str)):
                    individual_errors.append(
                        {
                            "error": f"Skipped file: 'tags' is not a list or string (type: {type(tags_value).__name__}).",
                            "file_path": str(md_file_path_obj),
                        }
                    )
                    continue

                tags_list = _tags_as_list(post.metadata)
                if old_tag in tags_list:
                    new_tags = [t for t in tags_list if t != old_tag]
                    if new_tag not in new_tags:
                        new_tags.append(new_tag)
                    post.metadata["tags"] = new_tags
                    if dry_run:
                        modified_files_paths.append(str(md_file_path_obj))
                    else:
                        save_error = _save_post(str(md_file_path_obj), post)
                        if save_error:
                            save_error["file_path"] = str(md_file_path_obj)
                            individual_errors.append(save_error)
                        else:
                            modified_files_paths.append(str(md_file_path_obj))

    return {
        "directory_path": directory_path_str,
        "old_tag": old_tag,
        "new_tag": new_tag,
        "recursive": recursive,
        "dry_run": dry_run,
        "files_scanned": files_scanned,
        "modified_files": modified_files_paths,
        "errors": individual_errors,
    }


@mcp_server.tool()
def validate_date_formats(
    directory_path_str: str, field_name: str = "date", expected_format_str: str = "%Y-%m-%d", recursive: bool = True
) -> Dict[str, Any]:
    """Validates date formats in frontmatter. Expects an absolute directory path."""
    directory_path = pathlib.Path(directory_path_str)
    if not directory_path.is_absolute():
        return {"error": f"Directory path must be absolute: {directory_path_str}"}
    if not directory_path.is_dir():
        return {"error": f"Directory not found: {directory_path_str}"}

    invalid_dates_info = []
    files_scanned = 0
    files_with_field_count = 0
    file_pattern = "**/*.md" if recursive else "*.md"

    for md_file_path_obj in directory_path.glob(file_pattern):
        if md_file_path_obj.is_file():
            files_scanned += 1
            post, load_error = _load_post(str(md_file_path_obj))
            if load_error:
                invalid_dates_info.append(
                    {
                        "file_path": str(md_file_path_obj),
                        "value": "N/A - Load Error",
                        "error": f"File load error: {load_error['error']}",
                    }
                )
                continue

            if post and field_name in post.metadata:
                files_with_field_count += 1
                date_value = post.metadata[field_name]
                if isinstance(date_value, str):
                    try:
                        dt.strptime(date_value, expected_format_str)
                    except ValueError as e:
                        invalid_dates_info.append(
                            {"file_path": str(md_file_path_obj), "value": date_value, "error": str(e)}
                        )
                elif isinstance(date_value, (dt, date)):
                    pass
                else:
                    invalid_dates_info.append(
                        {
                            "file_path": str(md_file_path_obj),
                            "value": str(date_value),  # Convert to string for reporting if not string or datetime
                            "error": f"Field value is not a string or date object (type: {type(date_value).__name__})",
                        }
                    )
            # If field doesn't exist, it's not invalid for this validation, just missing.

    return {
        "directory_path": directory_path_str,
        "field_name_validated": field_name,
        "expected_format": expected_format_str,
        "recursive": recursive,
        "files_scanned": files_scanned,
        "files_with_field": files_with_field_count,
        "invalid_date_entries": invalid_dates_info,
    }


def main():
    """Entry point for the Hugo Frontmatter MCP server."""
    print("Starting Hugo Frontmatter MCP server. Expects absolute paths.", file=sys.stderr)
    mcp_server.run()


if __name__ == "__main__":
    main()
