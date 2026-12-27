"""A person's own settings: one `settings.json` in a folder of theirs, laid over what the app ships.

    settings = load()                              reads and checks the whole file; no file is fine
    config = apply("worker", shipped, settings)    a copy of a part's config with the settings in it
    check_not_looser(shipped, config)              a second look at isolation, by other code

`schema.json` says what may be set, by whom and how. `load.js` does the same for the page. The parts
never read the file themselves, and nothing here reads the state folder but the one line that names
the settings folder.
"""

from .applying import apply, concerning
from .checking import SettingsError, check
from .loaded import Settings, TooOld, folder_problems, for_worker, from_host
from .reading import SETTINGS_VARIABLE, find_folder, load, remember_folder
from .strictness import Looser, check_not_looser, looser

__all__ = ["Looser", "SETTINGS_VARIABLE", "Settings", "SettingsError", "TooOld", "apply", "check", "check_not_looser", "concerning",
           "find_folder", "folder_problems", "for_worker", "from_host", "load", "looser", "remember_folder"]
