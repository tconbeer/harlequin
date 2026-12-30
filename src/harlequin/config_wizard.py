from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any, Sequence

import questionary
import tomlkit
from rich import print as rich_print
from rich.markup import escape
from rich.panel import Panel

from harlequin.adapter import HarlequinAdapter
from harlequin.colors import HARLEQUIN_QUESTIONARY_STYLE, VALID_THEMES, YELLOW
from harlequin.config import (
    ConfigFile,
    Profile,
    get_highest_priority_existing_config_file,
    load_profile_and_keymaps,
    sluggify_option_name,
)
from harlequin.core_options import DEFAULT_CODE_EDITOR, VALID_CODE_EDITORS
from harlequin.exception import HarlequinWizardError, pretty_print_error
from harlequin.options import AbstractOption, ListOption
from harlequin.plugins import load_adapter_plugins, load_keymap_plugins
from harlequin.redact import redact_profile


def wizard(config_path: Path | None) -> None:
    try:
        _wizard(config_path)
    except KeyboardInterrupt:
        print("Cancelled config updates. No changes were made to any files.")
        return
    except HarlequinWizardError as e:
        pretty_print_error(e)
        return


def _wizard(config_path: Path | None) -> None:
    path = _prompt_for_path(config_path)
    config_file = ConfigFile(path)
    config = config_file.relevant_config

    # extract existing profiles from config file.
    if "profiles" not in config:
        config["profiles"] = {}
    profiles = config["profiles"]

    profile_name = _prompt_for_profile_name(profiles)
    selected_profile = profiles.get(profile_name, {})

    adapters = load_adapter_plugins()
    adapter = questionary.select(
        message="Which adapter should this profile use?",
        choices=sorted(adapters.keys()),
        default=selected_profile.get("adapter", "duckdb"),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    adapter_cls = adapters[adapter]

    conn_str = questionary.text(
        message="What connection string(s) should this profile use?",
        instruction="Separate items by a space. Quote a single item containing spaces.",
        default=" ".join(selected_profile.get("conn_str", [])),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    # only prompt for read-only if the adapter supports it
    read_only = False
    if adapter_cls.IMPLEMENTS_READ_ONLY:
        read_only = questionary.confirm(
            message="Should this profile connect read-only?",
            default=bool(selected_profile.get("read_only", False)),
            style=HARLEQUIN_QUESTIONARY_STYLE,
        ).unsafe_ask()

    theme = questionary.select(
        message="What theme should this profile use?",
        choices=sorted(VALID_THEMES.keys()),
        default=selected_profile.get("theme", "harlequin"),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    code_editor = questionary.select(
        message="What code editor should this profile use?",
        choices=list(VALID_CODE_EDITORS),
        default=selected_profile.get("code_editor", DEFAULT_CODE_EDITOR),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    keymap_choices = [
        questionary.Choice(
            title=opt,
            checked=opt in selected_profile.get("keymap_name", ["vscode"]),
        )
        for opt in _all_keymap_names(config_path=config_path)
    ]

    keymap_name = questionary.checkbox(
        message="Which keymaps would you like to use?",
        choices=keymap_choices,
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    # two questions, because they are two limits: what leaves the database,
    # and what the Results Viewer holds of it.
    raw_limit = questionary.text(
        message="How many rows should each query fetch from the database?",
        instruction="Leave blank for app defaults; enter -1 for no limit.",
        validate=_validate_int_or_blank,
        default=str(selected_profile.get("limit", "")),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()
    limit = None if raw_limit == "" else int(raw_limit)

    viewer_max_rows = int(
        questionary.text(
            message="How many rows should the Results Viewer hold?",
            instruction="Enter -1 for no limit.",
            validate=_validate_int,
            default=str(selected_profile.get("viewer_max_rows", 100000)),
            style=HARLEQUIN_QUESTIONARY_STYLE,
        ).unsafe_ask()
    )

    show_files = questionary.path(
        message="Show local files from a directory? (Leave blank to hide)",
        validate=_validate_dir_or_blank,
        only_directories=True,
        default=str(selected_profile.get("show_files", "")),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    show_s3 = questionary.text(
        message="Show cloud storage files?",
        instruction=(
            "Enter bucket name or URI (or `all`), or leave blank to hide "
            "cloud storage viewer."
        ),
        default=str(selected_profile.get("show_s3", "")),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    locale = questionary.text(
        message="What locale should Harlequin use for formatting numbers?",
        instruction="Leave blank to use the system locale.",
        default=selected_profile.get("locale", ""),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    ssh_options = _prompt_for_ssh_options(selected_profile)

    adapter_option_choices = (
        [
            questionary.Choice(
                title=opt.name,
                checked=sluggify_option_name(opt.name) in selected_profile,
            )
            for opt in adapter_cls.ADAPTER_OPTIONS
        ]
        if adapter_cls.ADAPTER_OPTIONS is not None
        else []
    )

    if adapter_option_choices:
        which = questionary.checkbox(
            message="Which of the following adapter options would you like to set?",
            choices=adapter_option_choices,
            style=HARLEQUIN_QUESTIONARY_STYLE,
        ).unsafe_ask()
    else:
        which = []

    adapter_options = {}
    if conn_str:
        adapter_options["conn_str"] = shlex.split(conn_str)
    _prompt_to_set_adapter_options(
        adapter_options=adapter_options,
        adapter_cls=adapter_cls,
        which=which,
        selected_profile=selected_profile,
    )

    default_profile = _prompt_to_set_default_profile(profile_name, config, profiles)

    new_profile: Profile = {
        "adapter": adapter,
        "theme": theme,
        "viewer_max_rows": viewer_max_rows,
        "keymap_name": keymap_name,
        "code_editor": code_editor,
    }

    if limit is not None and limit >= 0:
        # only when there is one: an unlimited fetch is the default, and a key
        # that says so is a line the reader has to work out the meaning of.
        new_profile["limit"] = limit

    if read_only:
        new_profile["read_only"] = read_only

    if show_files:
        new_profile["show_files"] = show_files

    if show_s3:
        new_profile["show_s3"] = show_s3

    if locale:
        new_profile["locale"] = locale

    new_profile.update(ssh_options)
    new_profile.update(adapter_options)

    _confirm_profile_generation(
        default_profile, profile_name, new_profile, adapter_cls.ADAPTER_OPTIONS
    )

    config["profiles"][profile_name] = new_profile

    # the wizard holds the file's whole Harlequin section, so a key it no
    # longer has -- a `default_profile` turned off -- is one to delete
    config_file.update(config=config, whole_section=True)
    config_file.write()


def _prompt_for_path(config_path: Path | None) -> Path:
    if config_path is None:
        existing = get_highest_priority_existing_config_file()
        raw_path: str = questionary.path(
            "What config file do you want to create or update?",
            default=str(existing) if existing is not None else ".harlequin.toml",
            validate=lambda p: (
                True if p.endswith(".toml") else "Must have a .toml extension"
            ),
            style=HARLEQUIN_QUESTIONARY_STYLE,
        ).unsafe_ask()
        path = Path(raw_path).expanduser().resolve()
    else:
        path = config_path
        rich_print(
            f"[italic]Updating the file at [bold {YELLOW}]{escape(str(path))}"
            f"[/ bold {YELLOW}]:[/]"
        )
    if path.suffix != ".toml":
        raise HarlequinWizardError(
            msg="Must create a file with a .toml extension.",
            title="Harlequin could not create your configuration.",
        )
    return path


def _prompt_for_profile_name(profiles: dict[str, Profile]) -> str:
    NEW_PROFILE_SENTINEL = "[Create a New Profile]"
    profile_name = NEW_PROFILE_SENTINEL
    if profiles:
        profile_name = questionary.select(
            message="Which profile would you like to update?",
            choices=[NEW_PROFILE_SENTINEL, *profiles.keys()],
            style=HARLEQUIN_QUESTIONARY_STYLE,
        ).unsafe_ask()
    if profile_name == NEW_PROFILE_SENTINEL:
        profile_name = questionary.text(
            message="What would you like to name your profile?",
            style=HARLEQUIN_QUESTIONARY_STYLE,
            validate=lambda x: True if x and x != "None" else "Cannot be empty or None",
        ).unsafe_ask()
    return profile_name


def _prompt_for_ssh_options(selected_profile: Profile) -> dict[str, Any]:
    """The tunnel's keys, asked for only when there is a tunnel.

    Not `ssh_allow_reuse`: it turns off the check that the local port is not
    already someone else's, and a run reads that one from the command line only.
    """
    tunneled = questionary.confirm(
        message="Do you connect via SSH?",
        default=bool(selected_profile.get("ssh_host")),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()
    if not tunneled:
        return {}

    ssh_host = questionary.text(
        message="What SSH destination should this profile tunnel through?",
        instruction=(
            "A Host alias from your ssh config, or host, user@host or "
            "ssh://user@host:port."
        ),
        default=str(selected_profile.get("ssh_host", "")),
        validate=lambda raw: bool(raw.strip()) or "Cannot be empty",
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    existing_forwards = selected_profile.get("ssh_forward", [])
    if isinstance(existing_forwards, str):
        existing_forwards = [existing_forwards]
    ssh_forward = questionary.text(
        message="What should it forward?",
        instruction=(
            "LOCAL:HOST:REMOTE, as ssh -L takes it; separate several by a "
            "space. Leave blank if your ssh config has a LocalForward. Point "
            "this profile's connection details at the local end."
        ),
        default=" ".join(existing_forwards),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    ssh_batch_mode = questionary.confirm(
        message="Should ssh fail rather than prompt for a passphrase or password?",
        default=bool(selected_profile.get("ssh_batch_mode", False)),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    raw_timeout = questionary.text(
        message="How many seconds should Harlequin wait for the forwards?",
        instruction="Leave blank for app defaults.",
        validate=_validate_seconds_or_blank,
        default=str(selected_profile.get("ssh_timeout", "")),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    options: dict[str, Any] = {"ssh_host": ssh_host.strip()}
    if ssh_forward.strip():
        options["ssh_forward"] = shlex.split(ssh_forward)
    if ssh_batch_mode:
        options["ssh_batch_mode"] = ssh_batch_mode
    if raw_timeout.strip():
        seconds = float(raw_timeout)
        # written the way it was typed: `30`, not `30.0`
        options["ssh_timeout"] = int(seconds) if seconds.is_integer() else seconds
    return options


def _prompt_to_set_adapter_options(
    adapter_options: dict[str, Any],
    adapter_cls: type[HarlequinAdapter],
    which: list[str],
    selected_profile: Profile,
) -> None:
    """
    Mutates passed adapter_options dict.
    """
    if which and adapter_cls.ADAPTER_OPTIONS is not None:
        for option in adapter_cls.ADAPTER_OPTIONS:
            if option.name not in which:
                continue
            value = option.to_questionary(
                selected_profile.get(sluggify_option_name(option.name))
            ).unsafe_ask()
            # A blank answer is not a value; False can be an explicit flag value.
            if value == "":
                continue
            if isinstance(option, ListOption):
                value = value.split(" ")
            adapter_options[sluggify_option_name(option.name)] = value


def _prompt_to_set_default_profile(
    profile_name: str, config: dict[str, Any], profiles: dict[str, Profile]
) -> str | None:
    possible_names = set([profile_name, *profiles.keys()])
    NO_DEFAULT_SENTINEL = "[No default]"
    default_profile: str = questionary.select(
        message="Would you like to set a default profile?",
        choices=[
            NO_DEFAULT_SENTINEL,
            *possible_names,
        ],
        default=config.get("default_profile", None),
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).unsafe_ask()

    if default_profile == NO_DEFAULT_SENTINEL:
        _ = config.pop("default_profile", None)
        return None
    else:
        config["default_profile"] = default_profile
        return default_profile


def _confirm_profile_generation(
    default_profile: str | None,
    profile_name: str,
    new_profile: Profile,
    adapter_options: Sequence[AbstractOption] | None = None,
) -> None:
    # raw TOML data, like everything on the write path, rather than a `Config`
    new_config: dict[str, Any] = (
        {} if default_profile is None else {"default_profile": default_profile}
    )
    # redact secrets from the displayed config preview
    new_config.update(
        {"profiles": {profile_name: redact_profile(new_profile, adapter_options)}}
    )
    new_config_toml = tomlkit.dumps(new_config).rstrip()

    rich_print("[italic] We generated the following profile:[/]")
    rich_print(
        Panel.fit(
            escape(new_config_toml),
            border_style=YELLOW,
        )
    )

    all_good = questionary.confirm(
        "Save this profile?",
        style=HARLEQUIN_QUESTIONARY_STYLE,
    ).ask()

    if not all_good:
        raise KeyboardInterrupt()


def _all_keymap_names(config_path: Path | None) -> list[str]:
    _, user_defined_keymaps = load_profile_and_keymaps(
        config_path=config_path, profile_name=None
    )
    all_keymaps = load_keymap_plugins(user_defined_keymaps=user_defined_keymaps)
    return [k for k in all_keymaps.keys()]


def _validate_int(raw: str) -> bool:
    try:
        int(raw)
    except ValueError:
        return False
    else:
        return True


def _validate_int_or_blank(raw: str) -> bool:
    """The limit prompt accepts blank, which means the app's default."""
    return not raw or _validate_int(raw)


def _validate_seconds_or_blank(raw: str) -> bool:
    """Blank means the app's default; anything else is a positive duration."""
    if not raw.strip():
        return True
    try:
        return float(raw) > 0
    except ValueError:
        return False


def _validate_dir_or_blank(raw: str) -> bool:
    if not raw:
        return True
    p = Path(raw)
    return p.exists() and p.is_dir()
