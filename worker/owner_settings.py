"""The owner's settings, as a worker runs under them.

Three layers: what the app ships, what the host sends (`GET /v1/settings/worker`), and the settings file of
this machine itself, which counts here only for what agents may not do. On the host the last two are one
file. Every layer can only tighten what agents may do: `lightkeeper.settings.apply` sees to it, and what came
out is looked at twice more, by code that shares nothing with it.

A worker reads all of it once, when it starts. When the host has other settings it takes nothing new, finishes
what it is doing and starts again (`Worker.start_again`).
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional

from lightkeeper import settings as owners
from lightkeeper.common import private_files
from lightkeeper.common.paths import Home

from .config import WorkerConfig, load_worker_config


class NotUsable(Exception):
    """No agent may run under these settings. `reason` is a key of the config's `settings_refused`: the
    service and the trace get those words. What is wrong in detail can hold a value of the owner's, so it
    goes into this machine's own log alone."""

    def __init__(self, reason: str, detail: Any):
        super().__init__(str(detail))
        self.reason = reason


class OwnerSettings:
    def __init__(self, own: Optional[owners.Settings] = None, host: Optional[owners.Settings] = None):
        self.own = own or owners.Settings()
        self.host = host

    def lay_over(self, shipped: Dict[str, Any]) -> Dict[str, Any]:
        """For `load_worker_config(apply=...)`: the whole config with these settings in it."""
        values = owners.apply("isolation", owners.apply("worker", shipped, self.own, self.host), self.own, self.host)
        owners.check_not_looser(shipped, values)
        return values

    def config(self, home: Home) -> WorkerConfig:
        try:
            config = load_worker_config(apply=self.lay_over)
        except owners.TooOld as error:
            raise NotUsable("too_old", error) from None
        except (owners.SettingsError, owners.Looser) as error:
            raise NotUsable("host" if self.host is not None else "own", error) from None
        close_own_folders(config, home, self.own.folder)
        return config

    def about(self) -> Dict[str, Any]:
        """For the trace: which keys count here, by name. Never a value."""
        own = self.own.names()
        host = self.host.names() if self.host is not None else own
        return {"digest": self.host.digest if self.host is not None else None, "own_digest": self.own.digest,
                "keys": host, "own_keys": self.own.names(of_a_joined_machine=True),
                "ignored": self.host.ignored if self.host is not None else []}


def close_own_folders(config: WorkerConfig, home: Home, settings_folder: Optional[str]) -> None:
    """In Lightkeeper's own folder, wherever that is, the whole of `state/` is closed to agents: the database,
    the page's files and the keys, not only the worker's part. So is the settings folder, in both places it
    can be: it says what agents may not do, and names commands that run as the person."""
    found = [home.state, home.settings] + ([settings_folder] if settings_folder else [])
    config.values["own_folders"] = list(dict.fromkeys(found))


def read_own(home: Home) -> owners.Settings:
    try:
        return owners.load(environ=dict(os.environ, LIGHTKEEPER_HOME=home.root))
    except owners.SettingsError as error:
        raise NotUsable("own", error) from None


def ask_host(client: Any) -> owners.Settings:
    try:
        return owners.from_host(client.worker_settings())
    except owners.TooOld as error:
        raise NotUsable("too_old", error) from None
    except owners.SettingsError as error:
        raise NotUsable("host", error) from None


# --- what they were last time -------------------------------------------------------------------


def _file(home: Home) -> str:
    return os.path.join(home.worker_state, "host-settings.json")


def remember(home: Home, answer: OwnerSettings, record: Callable[..., None]) -> None:
    """Tells the trace when they are other ones than at the last start, and keeps what the host sent for
    `lightkeeper check --isolation`, which asks no service."""
    about = answer.about()
    before = _remembered(home)
    names: List[str] = about["keys"] + about["own_keys"]
    if (before.get("digest"), before.get("own_digest")) != (about["digest"], about["own_digest"]) and (before or names):
        record("worker.settings_applied", None, names=", ".join(dict.fromkeys(names)) or "-", **about)
    host = answer.host
    private_files.write_private_json(_file(home), {
        "digest": about["digest"], "own_digest": about["own_digest"], "version": owners.schema.SCHEMA["version"],
        "settings": host.values if host is not None else {}})


def last_from_host(home: Home) -> Optional[owners.Settings]:
    """What the host sent last. None on a machine whose worker has not run yet. A proof made without it is
    one for other limits, so the worker makes its own."""
    kept = _remembered(home)
    try:
        return owners.from_host(kept) if kept else None
    except owners.SettingsError:
        return None


def _remembered(home: Home) -> Dict[str, Any]:
    try:
        kept = private_files.read_json(_file(home))
    except (OSError, ValueError):
        return {}
    return kept if isinstance(kept, dict) else {}
