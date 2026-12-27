"""Makes everything `up` needs on this machine: name, settings, folders and keys. Safe to repeat."""

from __future__ import annotations

import fcntl
import os
import re
import secrets
from typing import Any, List, Mapping, Optional

from lightkeeper.common import private_files
from lightkeeper.common.paths import Home, check_socket_path
from lightkeeper.control import checks, identity, settings_edit
from lightkeeper.control.identity import HOST, Identity
from lightkeeper.control.remote import shared
from lightkeeper.control.remote.look import overlaps
from lightkeeper.control.words import refusal, refuse
from lightkeeper.settings import Settings, folder_problems

INSTALLATION = re.compile(r"[0-9a-f]{32}")


def init(home: Home, environment: Mapping[str, str], config: Mapping[str, Any], folder: Optional[str],
         name: Optional[str], settings_folder: Optional[str]) -> Identity:
    """This machine becomes a host, or stays the one it is. The keys are made by the caller."""
    me = identity.find(home)
    if me and me.role != HOST:
        raise refuse("is_joined", host=me.host.ssh if me.host else "-")
    if me and name not in (None, me.name):
        raise refuse("has_a_name", name=me.name)
    me = me or Identity(identity.checked_name(name), HOST)
    code = checked_folder(home, config, folder) if folder is not None else None
    make_folders(home)
    choose_settings(home, settings_folder)
    add_folder(home, environment, me.name, code)
    identity.save(home, me)
    return me


def choose_settings(home: Home, settings_folder: Optional[str]) -> None:
    if settings_folder is not None:
        chosen = settings_edit.choose_folder(home, settings_folder)
        settings_edit.start_file(chosen)
        settings_edit.remember(home, chosen)


def checked_folder(home: Home, config: Mapping[str, Any], folder: str) -> str:
    """A folder with your code, whole, or a reason why it cannot be one. Asked before anything is made."""
    if os.getuid() == 0:
        raise refuse("lacks_not_root")
    path = os.path.realpath(os.path.expanduser(folder))
    if not os.path.isdir(path):
        raise refuse("lacks_folder", path=path)
    if overlaps(path, home.root):
        raise refuse("lacks_apart_folders", path=path, other=home.root)
    for one in (path, home.root):
        if checks.cannot_be_closed(one, config):
            raise refuse("lacks_closable_path", path=one)
    return path


def add_folder(home: Home, environment: Mapping[str, str], machine: str, folder: Optional[str]) -> Settings:
    """Adds a code folder to this machine's own, unless it lies in one of them already."""
    settings = settings_edit.load(home, environment)
    folders: List[str] = settings.machine(machine)["folders"]
    if folder is None:
        if not folders:
            raise refuse("needs_a_folder")
        return settings
    held = [os.path.realpath(os.path.expanduser(one)) for one in folders]
    if any(folder == one or folder.startswith(one.rstrip("/") + "/") for one in held):
        return settings
    settings_edit.set_folders(home, environment, machine, folders + [settings_edit.with_tilde(folder)])
    return settings_edit.load(home, environment)


def problems_here(settings: Settings, machine: str, home: Home) -> List[str]:
    return folder_problems(settings, machine, home.root)


def make_folders(home: Home) -> None:
    try:
        for path in (home.service_socket, home.forwarded_socket, home.page_socket):
            check_socket_path(path)
        shared.home_at(home.root)
        if shared.owner_of(home) is not None:
            raise refuse("home_is_a_hosts", path=home.root)
        for folder in (home.root, home.state, home.service_state, home.worker_state, home.page_state, home.keys,
                       home.logs, home.work, home.code):
            private_files.make_private_dir(folder)
        installation_id(home)
    except shared.Refused as error:
        raise refusal(error) from None
    except (OSError, ValueError, private_files.NotPrivate) as error:
        raise refuse("folders_not_made", reason=error) from None


def installation_id(home: Home) -> str:
    """What this installation is called on the machines it adds, and to those that join it, so that two
    never share a folder. Made on first use, and never changed: it would be taken for another one."""
    private_files.make_private_dir(home.state)
    descriptor = os.open(home.installation_file, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        found = os.read(descriptor, 100).decode("ascii", "replace").strip()
        if not INSTALLATION.fullmatch(found):
            found = secrets.token_hex(16)
            os.lseek(descriptor, 0, os.SEEK_SET)
            os.ftruncate(descriptor, 0)
            os.write(descriptor, (found + "\n").encode("ascii"))
        return found
    finally:
        os.close(descriptor)
