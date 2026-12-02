from __future__ import annotations

import pytest
from textual.app import App
from textual.containers import VerticalScroll
from textual.widgets import Collapsible

from harlequin.components.debug_info import (
    DebugInfoScreen,
    DebugWidget,
    WidgetType,
)


def _collapsible(
    widget_id: str,
    children: list[DebugWidget] | None = None,
    collapsed: bool = True,
) -> DebugWidget:
    return DebugWidget(
        widget_type=WidgetType.COLLAPSIBLE,
        title=widget_id,
        content=children or [],
        collapsed=collapsed,
        id=widget_id,
    )


def _markdown(text: str) -> DebugWidget:
    return DebugWidget(widget_type=WidgetType.MARKDOWN, title="", content=text)


def _screen() -> DebugInfoScreen:
    long_text = "\n\n".join(f"line {i}" for i in range(200))
    return DebugInfoScreen(
        harlequin_details=[
            _collapsible(
                "collapsible-harlequin-details",
                [
                    _markdown(long_text),
                    _collapsible("collapsible-active-profile-config"),
                    _collapsible("collapsible-full-config"),
                ],
                collapsed=False,
            )
        ],
        adapter_details=[
            _collapsible(
                "collapsible-adapter-details",
                [
                    _collapsible("collapsible-adapter-details-section"),
                    _collapsible("collapsible-adapter-options"),
                ],
            )
        ],
    )


@pytest.mark.asyncio
async def test_debug_info_screen_move_focus_visits_every_collapsible() -> None:
    """Regression test for #1201: move_focus() used to raise NoMatches."""
    app = App[None]()
    async with app.run_test() as pilot:
        screen = _screen()
        await app.push_screen(screen)
        await pilot.pause()

        screen.set_focus(screen.query_one("#collapsible-harlequin-details"))

        def cycle(steps: int) -> list[str | None]:
            visited: list[str | None] = []
            for _ in range(steps):
                screen.move_focus(1)
                assert screen.focused is not None
                visited.append(screen.focused.id)
            return visited

        # Children of the collapsed "Adapter Details" cannot take focus.
        assert cycle(4) == [
            "collapsible-active-profile-config",
            "collapsible-full-config",
            "collapsible-adapter-details",
            "collapsible-harlequin-details",
        ]

        screen.query_one("#collapsible-adapter-details", Collapsible).collapsed = False
        await pilot.pause()
        assert cycle(6) == [
            "collapsible-active-profile-config",
            "collapsible-full-config",
            "collapsible-adapter-details",
            "collapsible-adapter-details-section",
            "collapsible-adapter-options",
            "collapsible-harlequin-details",
        ]


@pytest.mark.asyncio
async def test_debug_info_screen_page_keys_scroll_the_content() -> None:
    """Regression test for #1201: pageup/pagedown must scroll the content."""
    app = App[None]()
    async with app.run_test() as pilot:
        screen = _screen()
        await app.push_screen(screen)
        await pilot.pause()
        scroll = screen.query_one("#debug_info_scroll", VerticalScroll)

        await pilot.press("pagedown")
        await pilot.wait_for_animation()
        assert scroll.scroll_y > 0

        await pilot.press("pageup")
        await pilot.wait_for_animation()
        assert scroll.scroll_y == 0
