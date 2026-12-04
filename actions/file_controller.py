# actions/file_controller.py
# File management — create, delete, move, rename, list, find, organize

import os
import shutil
import subprocess
import sys
from pathlib import Path
from datetime import datetime

from core.safety import (
    WorkspaceEscapeError,
    resolve_for_read,
    resolve_user_path,
    sensitive_names,
)

def _home() -> Path:
    return Path.home()


def _checked(raw, *, destructive: bool = False) -> Path:
    """Resolve a path that is about to be changed; raises WorkspaceEscapeError if not allowed.

    Changes must stay inside the user's home folder, away from credential and AppData
    folders, and the home folder and its standard folders (Desktop, Documents, ...) cannot
    themselves be deleted, moved or renamed. See core.safety.resolve_user_path.
    """
    return resolve_user_path(raw, _home(), destructive=destructive)


def _checked_read(raw) -> Path:
    """Resolve a path that is about to be read, opened or copied from.

    Refuses credential folders and secret-looking files (API keys, .env, private keys).
    See core.safety.resolve_for_read.
    """
    return resolve_for_read(raw, _home())


def _blocked(error: Exception) -> str:
    return f"Blocked for safety: {error}"


def _get_desktop() -> Path:
    return Path.home() / "Desktop"

def _get_downloads() -> Path:
    return Path.home() / "Downloads"

def _resolve_path(raw: str) -> Path:
    shortcuts = {
        "desktop":   Path.home() / "Desktop",
        "downloads": Path.home() / "Downloads",
        "documents": Path.home() / "Documents",
        "pictures":  Path.home() / "Pictures",
        "music":     Path.home() / "Music",
        "videos":    Path.home() / "Videos",
        "home":      Path.home(),
    }
    lower = raw.strip().lower()
    if lower in shortcuts:
        return shortcuts[lower]
    return Path(raw).expanduser()

def _format_size(bytes_size: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if bytes_size < 1024:
            return f"{bytes_size:.1f} {unit}"
        bytes_size /= 1024
    return f"{bytes_size:.1f} TB"


# ── NEW: open file with OS default app ────────────────────────────────────────
def open_file(path: str, name: str = "") -> str:
    """
    Opens a file or folder using the OS default application.
    Works on Windows (os.startfile), Mac (open), Linux (xdg-open).
    Also searches common locations if the file is not found at the given path.
    """
    # Build candidate paths to try
    candidates = []

    if name:
        # Try path + name combined
        candidates.append(_resolve_path(path) / name)

    if path and path.strip():
        # Try the raw path directly
        candidates.append(Path(path).expanduser())

    if name:
        # Search common locations for the filename
        for folder in ["Documents", "Desktop", "Downloads", "home"]:
            candidates.append(_resolve_path(folder) / name)

    # Try each candidate
    target = None
    for c in candidates:
        if c.exists():
            target = c
            break

    # Last resort — search home directory
    if target is None and name:
        for found in Path.home().rglob(name):
            target = found
            break

    if target is None:
        searched = name or path
        return (
            f"Could not find '{searched}'. "
            f"Try specifying the full path, e.g. C:\\Users\\YourName\\Documents\\{searched}"
        )

    try:
        target = _checked_read(target)
    except WorkspaceEscapeError as e:
        return _blocked(e)

    try:
        if sys.platform == "win32":
            os.startfile(str(target))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return f"Opened: {target.name}"
    except Exception as e:
        return f"Could not open '{target.name}': {e}"


def list_files(path: str = "desktop", show_hidden: bool = False) -> str:
    try:
        target = _resolve_path(path)
        if not target.exists():
            return f"Path not found: {target}"
        if not target.is_dir():
            return f"Not a directory: {target}"
        items = []
        for item in sorted(target.iterdir()):
            if not show_hidden and item.name.startswith("."):
                continue
            if item.is_dir():
                items.append(f"📁 {item.name}/")
            else:
                size = _format_size(item.stat().st_size)
                items.append(f"📄 {item.name} ({size})")
        if not items:
            return f"Directory is empty: {target}"
        return f"Contents of {target.name}/ ({len(items)} items):\n" + "\n".join(items)
    except PermissionError:
        return f"Permission denied: {path}"
    except Exception as e:
        return f"Error listing files: {e}"


def create_file(path: str, content: str = "") -> str:
    try:
        target = _checked(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"File created: {target.name}"
    except WorkspaceEscapeError as e:
        return _blocked(e)
    except Exception as e:
        return f"Could not create file: {e}"


def create_folder(path: str) -> str:
    try:
        target = _checked(path)
        target.mkdir(parents=True, exist_ok=True)
        return f"Folder created: {target}"
    except WorkspaceEscapeError as e:
        return _blocked(e)
    except Exception as e:
        return f"Could not create folder: {e}"


def delete_file(path: str, confirm: bool = True) -> str:
    try:
        target = _checked(path, destructive=True)
        if not target.exists():
            return f"Not found: {path}"
        try:
            import send2trash
        except ImportError:
            # Never fall back to a permanent delete: it cannot be undone.
            return "Cannot delete: the send2trash package is not installed, so nothing was deleted."
        send2trash.send2trash(str(target))
        return f"Moved to Recycle Bin: {target.name}"
    except WorkspaceEscapeError as e:
        return _blocked(e)
    except PermissionError:
        return f"Permission denied: {path}"
    except Exception as e:
        return f"Could not delete: {e}"


def move_file(source: str, destination: str) -> str:
    try:
        src = _checked(source, destructive=True)
        dst = _resolve_path(destination)
        if not src.exists():
            return f"Source not found: {source}"
        if dst.is_dir():
            dst = dst / src.name
        dst = _checked(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return f"Moved: {src.name} → {dst.parent.name}/"
    except WorkspaceEscapeError as e:
        return _blocked(e)
    except Exception as e:
        return f"Could not move: {e}"


def copy_file(source: str, destination: str) -> str:
    try:
        src = _checked_read(source)
        dst = _resolve_path(destination)
        if not src.exists():
            return f"Source not found: {source}"
        if dst.is_dir():
            dst = dst / src.name
        dst = _checked(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            # Skip secret-looking files (and, for the home folder, the protected folders)
            shutil.copytree(
                str(src), str(dst),
                ignore=lambda directory, names: sensitive_names(directory, names, _home()),
            )
        else:
            shutil.copy2(str(src), str(dst))
        return f"Copied: {src.name} → {dst.parent.name}/"
    except WorkspaceEscapeError as e:
        return _blocked(e)
    except Exception as e:
        return f"Could not copy: {e}"


def rename_file(path: str, new_name: str) -> str:
    try:
        target   = _checked(path, destructive=True)
        new_path = _checked(target.parent / new_name)
        if not target.exists():
            return f"Not found: {path}"
        if new_path.exists():
            return f"A file named '{new_name}' already exists."
        target.rename(new_path)
        return f"Renamed: {target.name} → {new_name}"
    except WorkspaceEscapeError as e:
        return _blocked(e)
    except Exception as e:
        return f"Could not rename: {e}"


def read_file(path: str, max_chars: int = 3000) -> str:
    try:
        target = _checked_read(path)
        if not target.exists():
            return f"File not found: {path}"
        if not target.is_file():
            return f"Not a file: {path}"
        content = target.read_text(encoding="utf-8", errors="ignore")
        if len(content) > max_chars:
            content = content[:max_chars] + f"\n\n... (truncated, {len(content)} total chars)"
        return content
    except WorkspaceEscapeError as e:
        return _blocked(e)
    except Exception as e:
        return f"Could not read file: {e}"


def write_file(path: str, content: str, append: bool = False) -> str:
    try:
        target = _checked(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with open(target, mode, encoding="utf-8") as f:
            f.write(content)
        action = "Appended to" if append else "Written to"
        return f"{action}: {target.name}"
    except WorkspaceEscapeError as e:
        return _blocked(e)
    except Exception as e:
        return f"Could not write file: {e}"


def find_files(name: str = "", extension: str = "", path: str = "home",
               max_results: int = 20) -> str:
    try:
        search_path = _resolve_path(path)
        if not search_path.exists():
            return f"Search path not found: {path}"
        results  = []
        pattern  = f"*{extension}" if extension else "*"
        for item in search_path.rglob(pattern):
            if item.is_file():
                if name and name.lower() not in item.name.lower():
                    continue
                size = _format_size(item.stat().st_size)
                results.append(f"📄 {item.name} ({size}) — {item.parent}")
                if len(results) >= max_results:
                    break
        if not results:
            query = name or extension or "files"
            return f"No {query} found in {search_path.name}/"
        return f"Found {len(results)} file(s):\n" + "\n".join(results)
    except Exception as e:
        return f"Search error: {e}"


def get_largest_files(path: str = "home", count: int = 10) -> str:
    try:
        search_path = _resolve_path(path)
        if not search_path.exists():
            return f"Path not found: {path}"
        files = []
        for item in search_path.rglob("*"):
            if item.is_file():
                try:
                    files.append((item.stat().st_size, item))
                except Exception:
                    continue
        files.sort(reverse=True)
        top = files[:count]
        if not top:
            return "No files found."
        lines = [f"Top {len(top)} largest files in {search_path.name}/:\n"]
        for size, f in top:
            lines.append(f"  {_format_size(size):>10}  {f.name}  ({f.parent})")
        return "\n".join(lines)
    except Exception as e:
        return f"Error: {e}"


def get_disk_usage(path: str = "home") -> str:
    try:
        target = _resolve_path(path)
        usage  = shutil.disk_usage(target)
        total  = _format_size(usage.total)
        used   = _format_size(usage.used)
        free   = _format_size(usage.free)
        pct    = usage.used / usage.total * 100
        return (
            f"Disk usage for {target}:\n"
            f"  Total : {total}\n"
            f"  Used  : {used} ({pct:.1f}%)\n"
            f"  Free  : {free}"
        )
    except Exception as e:
        return f"Could not get disk usage: {e}"


def organize_desktop() -> str:
    try:
        desktop  = _get_desktop()
        type_map = {
            "Images":    [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico"],
            "Documents": [".pdf", ".doc", ".docx", ".txt", ".xls", ".xlsx", ".ppt", ".pptx", ".csv"],
            "Videos":    [".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm"],
            "Music":     [".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma"],
            "Archives":  [".zip", ".rar", ".7z", ".tar", ".gz"],
            "Code":      [".py", ".js", ".html", ".css", ".json", ".xml", ".ts", ".cpp", ".java"],
        }
        moved   = []
        skipped = []
        for item in desktop.iterdir():
            if item.is_dir() or item.name.startswith("."):
                continue
            ext        = item.suffix.lower()
            target_dir = None
            for folder, extensions in type_map.items():
                if ext in extensions:
                    target_dir = desktop / folder
                    break
            if target_dir is None:
                target_dir = desktop / "Others"
            target_dir.mkdir(exist_ok=True)
            new_path = target_dir / item.name
            if new_path.exists():
                skipped.append(item.name)
                continue
            shutil.move(str(item), str(new_path))
            moved.append(f"{item.name} → {target_dir.name}/")
        result = f"Desktop organized. {len(moved)} files moved."
        if moved:
            result += "\n" + "\n".join(moved[:10])
            if len(moved) > 10:
                result += f"\n... and {len(moved)-10} more."
        if skipped:
            result += f"\n{len(skipped)} files skipped (already exist)."
        return result
    except Exception as e:
        return f"Could not organize desktop: {e}"


def get_file_info(path: str) -> str:
    try:
        target = Path(path).expanduser()
        if not target.exists():
            return f"Not found: {path}"
        stat = target.stat()
        info = {
            "Name":      target.name,
            "Type":      "Folder" if target.is_dir() else "File",
            "Size":      _format_size(stat.st_size),
            "Location":  str(target.parent),
            "Created":   datetime.fromtimestamp(stat.st_ctime).strftime("%Y-%m-%d %H:%M"),
            "Modified":  datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "Extension": target.suffix or "None",
        }
        return "\n".join(f"  {k}: {v}" for k, v in info.items())
    except Exception as e:
        return f"Could not get file info: {e}"


# ══════════════════════════════════════════════════════════════════════════════
# Main dispatcher
# ══════════════════════════════════════════════════════════════════════════════
def file_controller(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None
) -> str:
    action  = (parameters or {}).get("action", "").lower().strip()
    path    = (parameters or {}).get("path", "desktop")
    name    = (parameters or {}).get("name", "")
    content = (parameters or {}).get("content", "")

    def _full_path(p: str, n: str) -> str:
        base = _resolve_path(p)
        if n:
            return str(base / n)
        return str(base)

    result = "Unknown action."

    try:
        # ── NEW: open action ──────────────────────────────────────────────
        if action == "open":
            result = open_file(path=path, name=name)

        elif action == "list":
            result = list_files(path)

        elif action == "create_file":
            full = _full_path(path, name)
            result = create_file(full, content=content)

        elif action == "create_folder":
            full = _full_path(path, name)
            result = create_folder(full)

        elif action == "delete":
            full = _full_path(path, name)
            result = delete_file(full)

        elif action == "move":
            full = _full_path(path, name)
            result = move_file(full, parameters.get("destination", ""))

        elif action == "copy":
            full = _full_path(path, name)
            result = copy_file(full, parameters.get("destination", ""))

        elif action == "rename":
            full = _full_path(path, name)
            result = rename_file(full, parameters.get("new_name", ""))

        elif action == "read":
            full = _full_path(path, name)
            result = read_file(full)

        elif action == "write":
            full = _full_path(path, name)
            result = write_file(
                full,
                content=content,
                append=parameters.get("append", False)
            )

        elif action == "find":
            result = find_files(
                name=name or parameters.get("name", ""),
                extension=parameters.get("extension", ""),
                path=path,
                max_results=parameters.get("max_results", 20)
            )

        elif action == "largest":
            result = get_largest_files(
                path=path,
                count=parameters.get("count", 10)
            )

        elif action == "disk_usage":
            result = get_disk_usage(path)

        elif action == "organize_desktop":
            result = organize_desktop()

        elif action == "info":
            full = _full_path(path, name)
            result = get_file_info(full)

        else:
            result = f"Unknown action: '{action}'"

    except Exception as e:
        result = f"File controller error: {e}"

    if player:
        player.write_log(f"[file] {result[:60]}")

    return result