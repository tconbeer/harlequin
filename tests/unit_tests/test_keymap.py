from harlequin.keymap import HarlequinKeyBinding, HarlequinKeyMap


def test_to_dict_omits_empty_key_display() -> None:
    binding = HarlequinKeyBinding(keys="ctrl+q", action="quit")

    assert binding.to_dict() == {"keys": "ctrl+q", "action": "quit"}


def test_to_dict_does_not_mutate_the_binding() -> None:
    binding = HarlequinKeyBinding(keys="ctrl+q", action="quit")

    binding.to_dict()
    binding.to_dict()

    assert binding.key_display is None
    assert binding.__dict__ == {"keys": "ctrl+q", "action": "quit", "key_display": None}


def test_to_dict_returns_a_copy() -> None:
    binding = HarlequinKeyBinding(keys="ctrl+q", action="quit")

    result = binding.to_dict()
    result.pop("action")

    assert binding.action == "quit"


def test_to_dict_keeps_key_display() -> None:
    binding = HarlequinKeyBinding(keys="ctrl+q", action="quit", key_display="^q")

    assert binding.to_dict() == {
        "keys": "ctrl+q",
        "action": "quit",
        "key_display": "^q",
    }


def test_keymap_to_dict() -> None:
    keymap = HarlequinKeyMap(
        name="vim",
        bindings=[
            HarlequinKeyBinding(keys="h", action="cursor_left"),
            HarlequinKeyBinding(keys="l", action="cursor_right", key_display="->"),
        ],
    )

    assert keymap.to_dict() == {
        "name": "vim",
        "bindings": [
            {"keys": "h", "action": "cursor_left"},
            {"keys": "l", "action": "cursor_right", "key_display": "->"},
        ],
    }