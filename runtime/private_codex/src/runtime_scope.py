"""Validate an operator-fixed project root and its private runtime directory."""
from pathlib import Path
import os
import json
import stat


PROJECT = Path(__file__).resolve().parents[1]


def resolve_project_root(project_root=None):
    raw = Path(PROJECT if project_root is None else project_root).expanduser().absolute()
    if any(path.is_symlink() for path in [raw, *raw.parents]):
        raise ValueError('Unsafe project ancestry')
    resolved = raw.resolve(strict=True)
    try:
        info = resolved.stat()
        runtime = resolved / '.runtime'
        runtime_info = runtime.stat()
    except OSError:
        raise ValueError('Project runtime anchor is unavailable') from None
    if (not resolved.is_dir() or info.st_uid != os.getuid()
            or runtime.is_symlink() or not runtime.is_dir()
            or runtime_info.st_uid != os.getuid()
            or stat.S_IMODE(runtime_info.st_mode) != 0o700
            or not (resolved / 'src' / 'daemon.py').is_file()):
        raise ValueError('Project root is not an operator-owned runtime anchor')
    return resolved


def runtime_path(root, *, project_root=None):
    project = resolve_project_root(project_root)
    raw = Path(root).expanduser().absolute()
    if any(path.is_symlink() for path in [raw, *raw.parents]):
        raise ValueError('Unsafe runtime ancestry')
    resolved = raw.resolve(strict=True)
    if not resolved.is_relative_to(project / '.runtime'):
        raise ValueError('Runtime must be inside the selected project .runtime')
    for path in [resolved, resolved / 'logs']:
        info = path.stat()
        if (path.is_symlink() or not path.is_dir() or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise ValueError('Runtime and logs must be private operator-owned directories')
    return resolved


# Modified 2027-01-01: reserved, non-executable prepared generation layout.
MANAGED_ROOT = '.laf-managed-v1'
MANAGED_DENIAL = Path('runtime/private_codex/.runtime/main/managed-generation-denied.json')


def _managed_signal(path):
    # This is a refusal-only signal; no path or file authorizes execution.
    # Inspect only the fixed prepared-prefix layout, never arbitrary plugin files.
    for root in (path, *path.parents):
        try:
            (root / MANAGED_DENIAL).lstat()
        except (FileNotFoundError, NotADirectoryError):
            pass
        else:
            return True
        if not ((root / 'runtime/private_codex/src/daemon.py').is_file()
                and (root / 'runtime/private_codex/.runtime/main').is_dir()):
            continue
        try:
            fd = os.open(root / 'plugin.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            continue
        except OSError:
            continue
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.getuid())
                    or not 0 < info.st_size <= 32768):
                continue
            raw = os.read(fd, 32769)
            if len(raw) != info.st_size:
                continue
            def pairs(items):
                result = {}
                for key, value in items:
                    if key in result:
                        raise ValueError('Duplicate configuration field')
                    result[key] = value
                return result
            value = json.loads(raw, object_pairs_hook=pairs)
            if isinstance(value, dict) and (value.get('schema') == 3 or value.get('profile') == 'managed-generation'):
                return True
        except (OSError, ValueError, UnicodeError, RecursionError):
            # Actual launcher configuration validation remains separate. With
            # no surviving managed signal, do not misclassify legacy metadata.
            continue
        finally:
            os.close(fd)
    return False


def require_unmanaged(*paths):
    """The explicit managed profile, denial marker, or reserved root refuses."""
    for value in (PROJECT, *paths):
        if value is None:
            continue
        path = Path(value).expanduser().absolute()
        resolved = path.resolve()
        if (MANAGED_ROOT in path.parts or MANAGED_ROOT in resolved.parts
                or _managed_signal(path) or (path != resolved and _managed_signal(resolved))):
            raise ValueError('Managed generation execution is blocked')
