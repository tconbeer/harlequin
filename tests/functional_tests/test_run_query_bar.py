from __future__ import annotations

import asyncio
import sys
import threading
from typing import Any, Awaitable, Callable
from unittest.mock import patch

import pytest
from textual.message import Message

import harlequin.app
from harlequin import Harlequin
from harlequin.adapter import HarlequinAdapter
from harlequin.app import QuerySubmitted
from harlequin.components.run_query_bar import MAX_PROGRESS_FAILURES
from harlequin.query import fetch
from tests.functional_tests.helpers import wait_for_any_table, wait_for_editor
from tests.waiting import wait_for, wait_for_value


@pytest.mark.asyncio
async def test_run_query_bar(
    app_all_adapters_small_db: Harlequin,
    app_snapshot: Callable[..., Awaitable[bool]],
    wait_for_workers: Callable[[Harlequin], Awaitable[None]],
    transaction_button_visible: Callable[[Harlequin], bool],
) -> None:
    app = app_all_adapters_small_db
    snap_results: list[bool] = []
    messages: list[Message] = []
    async with app.run_test(size=(120, 36), message_hook=messages.append) as pilot:
        await wait_for_workers(app)
        editor = await wait_for_editor(pilot, app)
        # initialization
        bar = app.run_query_bar
        assert bar.limit_checkbox.value is False
        assert bar.limit_input.value == "500"
        assert bar.limit_value is None

        # query without any limit by clicking the button;
        # dataset has 857 records
        editor.text = "select * from drivers"
        await pilot.click("#run_query")
        await wait_for_workers(app)
        await pilot.pause()
        await wait_for_workers(app)
        await pilot.pause()
        await wait_for_workers(app)
        await pilot.pause()
        await pilot.wait_for_scheduled_animations()
        table = app.results_viewer.get_visible_table()
        assert table
        assert table.row_count == table.source_row_count == 857
        assert table.fetch_truncated is False
        # nothing was cut short, so the count is exact and says so
        assert app.results_viewer.border_title == "Query Results (857 Records)"
        snap_results.append(await app_snapshot(app, "No limit"))

        # apply a limit by clicking the limit checkbox
        await pilot.click(bar.limit_checkbox.__class__)
        assert bar.limit_checkbox.value is True
        assert bar.limit_value == 500
        await pilot.click("#run_query")
        await wait_for_workers(app)
        await pilot.pause()
        await wait_for_workers(app)
        await pilot.pause()
        await wait_for_workers(app)
        await pilot.pause()
        await pilot.wait_for_scheduled_animations()
        table = app.results_viewer.get_visible_table()
        assert table
        # 501 fetched: one row more than the limit is what proves there are
        # more, and it is not kept.
        assert table.row_count == 500
        assert table.source_row_count == 501
        assert table.fetch_truncated is True
        assert app.results_viewer.border_title == (
            "Query Results (Showing 500 of >500 Records)"
        )
        snap_results.append(await app_snapshot(app, "Limit 500"))

        # type an invalid limit, checkbox should be unchecked
        # and a tooltip should appear on hover
        await pilot.click(bar.limit_input.__class__)
        await pilot.press("a")
        assert bar.limit_input.value == "a500"
        assert bar.limit_value is None
        assert bar.limit_checkbox.value is False
        assert bar.limit_input.tooltip is not None
        await pilot.pause()
        await pilot.wait_for_scheduled_animations()
        snap_results.append(await app_snapshot(app, "Invalid limit"))

        # type a valid limit
        await pilot.press("backspace")
        await pilot.press("delete")
        await pilot.press("1")
        assert bar.limit_input.value == "100"
        assert bar.limit_value == 100
        assert bar.limit_checkbox.value is True
        assert bar.limit_input.tooltip is None

        # run the query with a smaller limit
        await pilot.click("#run_query")
        await wait_for_workers(app)
        await pilot.pause()
        await wait_for_workers(app)
        await pilot.pause()
        await wait_for_workers(app)
        await pilot.pause()
        await pilot.wait_for_scheduled_animations()
        table = app.results_viewer.get_visible_table()
        assert table
        assert table.row_count == 100
        assert table.source_row_count == 101
        snap_results.append(await app_snapshot(app, "Limit 100"))

        if not transaction_button_visible(app):
            assert all(snap_results)


@pytest.mark.py12
@pytest.mark.skipif(
    sys.version_info < (3, 12), reason="SQLite in Python < 3.12 won't show txn button"
)
@pytest.mark.asyncio
async def test_transaction_button(
    app_small_sqlite: Harlequin,
    app_snapshot: Callable[..., Awaitable[bool]],
    wait_for_workers: Callable[[Harlequin], Awaitable[None]],
) -> None:
    app = app_small_sqlite
    snap_results: list[bool] = []
    async with app.run_test(size=(120, 36)) as pilot:
        await wait_for_workers(app)
        await wait_for_editor(pilot, app)
        connection = await wait_for_value(
            pilot, lambda: app.connection, description="the app to connect"
        )

        assert connection.transaction_mode
        assert connection.transaction_mode.label == "Auto"
        snap_results.append(await app_snapshot(app, "Initialize with Tx: Auto"))
        await pilot.click("#transaction_button")
        await wait_for(
            pilot,
            lambda: (
                connection.transaction_mode is not None
                and connection.transaction_mode.label == "Manual"
            ),
            description="the transaction mode to switch to Manual",
        )
        await pilot.wait_for_animation()
        assert connection.transaction_mode
        assert connection.transaction_mode.commit is not None
        assert connection.transaction_mode.rollback is not None
        snap_results.append(await app_snapshot(app, "After click with Tx: Manual"))

        assert all(snap_results)


@pytest.mark.asyncio
async def test_a_configured_limit_is_in_force_from_the_first_query(
    duckdb_adapter: type[HarlequinAdapter],
    wait_for_workers: Callable[[Harlequin], Awaitable[None]],
) -> None:
    """`--limit` sets the input and checks the box, so it actually limits.

    Which is the whole of what makes it the same option as `hsql --limit`: the
    number in the bar is what `cursor.set_limit()` receives.
    """
    app = Harlequin(
        duckdb_adapter([":memory:"], no_init=True),
        connection_hash="limited",
        query_limit=10,
    )
    async with app.run_test() as pilot:
        await wait_for_workers(app)
        editor = await wait_for_editor(pilot, app)
        bar = app.run_query_bar
        assert bar.limit_checkbox.value is True
        assert bar.limit_input.value == "10"
        assert bar.limit_value == 10

        editor.text = "select * from range(100)"
        await pilot.press("ctrl+j")
        table = await wait_for_any_table(pilot, app)
        assert table.row_count == 10
        assert table.fetch_truncated is True
        assert app.results_viewer.border_title == (
            "Query Results (Showing 10 of >10 Records)"
        )


@pytest.mark.asyncio
async def test_no_configured_limit_leaves_the_box_unchecked(
    app_small_duck: Harlequin,
    wait_for_workers: Callable[[Harlequin], Awaitable[None]],
) -> None:
    """A human watching a viewport can afford a full fetch, so nothing configured
    means nothing limited -- with 500 in the input to start from."""
    app = app_small_duck
    async with app.run_test() as pilot:
        await wait_for_workers(app)
        await wait_for_editor(pilot, app)
        assert app.run_query_bar.limit_checkbox.value is False
        assert app.run_query_bar.limit_input.value == "500"
        assert app.run_query_bar.limit_value is None


@pytest.mark.asyncio
async def test_progress_bar_shows_while_a_query_runs_and_hides_after(
    app: Harlequin,
) -> None:
    fetching = threading.Event()
    release = threading.Event()

    def slow_fetch(*args: Any, **kwargs: Any) -> Any:
        fetching.set()
        release.wait(timeout=10)
        return fetch(*args, **kwargs)

    async with app.run_test() as pilot:
        await wait_for_editor(pilot, app)
        connection = await wait_for_value(
            pilot, lambda: app.connection, description="the app to connect"
        )
        bar = app.run_query_bar
        progress_bar = bar.progress_bar
        assert progress_bar.has_class("hidden")
        with (
            patch.object(harlequin.app, "fetch", slow_fetch),
            patch.object(connection, "query_progress", return_value=0.5),
        ):
            app.post_message(QuerySubmitted(queries=["select 1 as a;"], limit=None))
            try:
                await wait_for(
                    pilot,
                    lambda: not progress_bar.has_class("hidden"),
                    description="the progress bar to show",
                    interval=0.05,
                )
                assert progress_bar.progress == 0.5
            finally:
                release.set()
            await wait_for(
                pilot,
                lambda: not bar.has_class("non-responsive"),
                description="the query to finish",
            )
        assert progress_bar.has_class("hidden")
        assert bar._progress_timer is None


@pytest.mark.asyncio
async def test_progress_bar_hides_when_progress_is_unknown(app: Harlequin) -> None:
    fetching = threading.Event()
    release = threading.Event()

    def slow_fetch(*args: Any, **kwargs: Any) -> Any:
        fetching.set()
        release.wait(timeout=10)
        return fetch(*args, **kwargs)

    async with app.run_test() as pilot:
        await wait_for_editor(pilot, app)
        connection = await wait_for_value(
            pilot, lambda: app.connection, description="the app to connect"
        )
        progress_bar = app.run_query_bar.progress_bar
        with (
            patch.object(harlequin.app, "fetch", slow_fetch),
            patch.object(connection, "query_progress", return_value=None) as polled,
        ):
            app.post_message(QuerySubmitted(queries=["select 1 as a;"], limit=None))
            try:
                await wait_for(
                    pilot,
                    lambda: polled.call_count >= 2,
                    description="progress to be polled",
                    interval=0.05,
                )
                assert progress_bar.has_class("hidden")
            finally:
                release.set()
            await wait_for(
                pilot,
                lambda: not app.run_query_bar.has_class("non-responsive"),
                description="the query to finish",
            )


@pytest.mark.asyncio
async def test_adapters_without_progress_are_never_polled(
    app: Harlequin,
) -> None:
    fetching = threading.Event()
    release = threading.Event()

    def slow_fetch(*args: Any, **kwargs: Any) -> Any:
        fetching.set()
        release.wait(timeout=10)
        return fetch(*args, **kwargs)

    with patch.object(app.adapter, "IMPLEMENTS_QUERY_PROGRESS", False):
        async with app.run_test() as pilot:
            await wait_for_editor(pilot, app)
            connection = await wait_for_value(
                pilot, lambda: app.connection, description="the app to connect"
            )
            with (
                patch.object(harlequin.app, "fetch", slow_fetch),
                patch.object(connection, "query_progress") as polled,
            ):
                app.post_message(QuerySubmitted(queries=["select 1 as a;"], limit=None))
                try:
                    assert await asyncio.get_running_loop().run_in_executor(
                        None, fetching.wait, 10
                    ), "the fetch never started"
                    await pilot.pause(0.6)
                finally:
                    release.set()
                await wait_for(
                    pilot,
                    lambda: not app.run_query_bar.has_class("non-responsive"),
                    description="the query to finish",
                )
            assert polled.call_count == 0
            assert app.run_query_bar._progress_timer is None


@pytest.mark.asyncio
async def test_a_failing_progress_source_is_polled_until_it_keeps_failing(
    app: Harlequin,
) -> None:
    release = threading.Event()

    def slow_fetch(*args: Any, **kwargs: Any) -> Any:
        release.wait(timeout=10)
        return fetch(*args, **kwargs)

    async with app.run_test() as pilot:
        await wait_for_editor(pilot, app)
        connection = await wait_for_value(
            pilot, lambda: app.connection, description="the app to connect"
        )
        bar = app.run_query_bar
        with (
            patch.object(harlequin.app, "fetch", slow_fetch),
            patch.object(
                connection, "query_progress", side_effect=RuntimeError("busy")
            ) as polled,
        ):
            app.post_message(QuerySubmitted(queries=["select 1 as a;"], limit=None))
            try:
                await wait_for(
                    pilot,
                    lambda: (
                        polled.call_count >= MAX_PROGRESS_FAILURES
                        and bar._progress_timer is None
                    ),
                    description="polling to stop",
                    interval=0.05,
                )
                assert polled.call_count == MAX_PROGRESS_FAILURES
                assert bar.has_class("non-responsive")
                assert bar.progress_bar.has_class("hidden")
                assert len(app.screen_stack) == 1
            finally:
                release.set()
            await wait_for(
                pilot,
                lambda: not bar.has_class("non-responsive"),
                description="the query to finish",
            )


@pytest.mark.asyncio
async def test_one_failed_poll_hides_the_bar_but_polling_continues(
    app: Harlequin,
) -> None:
    async with app.run_test() as pilot:
        await wait_for_editor(pilot, app)
        bar = app.run_query_bar
        outcomes: list[Any] = [0.5, RuntimeError("busy"), 0.75]

        def source() -> float | None:
            outcome = outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome  # type: ignore[no-any-return]

        bar.query_progress = source
        bar.set_not_responsive()
        try:
            await wait_for(
                pilot,
                lambda: (
                    bar.progress_bar.progress == 0.5
                    and not bar.progress_bar.has_class("hidden")
                ),
                description="the first poll to show",
                interval=0.05,
            )
            await wait_for(
                pilot,
                lambda: (
                    bar.progress_bar.progress == 0.75
                    and not bar.progress_bar.has_class("hidden")
                ),
                description="polling to resume after a failure",
                interval=0.05,
            )
            assert bar._progress_timer is not None
        finally:
            bar.set_responsive()


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), "50%"])
async def test_a_non_numeric_progress_hides_the_bar_quietly(
    app: Harlequin, bad_value: Any
) -> None:
    async with app.run_test() as pilot:
        await wait_for_editor(pilot, app)
        bar = app.run_query_bar
        calls: list[None] = []

        def source() -> Any:
            calls.append(None)
            return bad_value

        bar.query_progress = source
        bar.set_not_responsive()
        try:
            await wait_for(
                pilot,
                lambda: len(calls) >= 3,
                description="progress to be polled",
                interval=0.05,
            )
            assert bar.progress_bar.has_class("hidden")
            assert bar._progress_timer is not None
            assert len(app.screen_stack) == 1
        finally:
            bar.set_responsive()


@pytest.mark.asyncio
async def test_a_slow_poll_from_one_query_does_not_touch_the_next(
    app: Harlequin,
) -> None:
    async with app.run_test() as pilot:
        await wait_for_editor(pilot, app)
        bar = app.run_query_bar
        polling_a = threading.Event()
        release_a = threading.Event()
        calls: list[None] = []

        def source() -> float | None:
            calls.append(None)
            if len(calls) == 1:
                polling_a.set()
                release_a.wait(timeout=10)
                return 0.9
            return 0.2

        shown: list[float] = []
        real_update = bar.progress_bar.update

        def recording_update(**kwargs: Any) -> None:
            shown.append(kwargs["progress"])
            real_update(**kwargs)

        bar.progress_bar.update = recording_update  # type: ignore[method-assign]
        bar.query_progress = source
        bar.set_not_responsive()
        try:
            assert await asyncio.get_running_loop().run_in_executor(
                None, polling_a.wait, 10
            ), "the first poll never started"
            bar.set_responsive()
            bar.set_not_responsive()
            release_a.set()
            await wait_for(
                pilot,
                lambda: (
                    bar.progress_bar.progress == 0.2
                    and not bar.progress_bar.has_class("hidden")
                ),
                description="the second query's own progress to show",
                interval=0.05,
            )
            assert 0.9 not in shown
        finally:
            release_a.set()
            bar.set_responsive()


@pytest.mark.asyncio
@pytest.mark.parametrize("width", [120, 80, 70])
async def test_progress_bar_leaves_the_cancel_button_in_view(
    app: Harlequin, width: int
) -> None:
    release = threading.Event()

    def slow_fetch(*args: Any, **kwargs: Any) -> Any:
        release.wait(timeout=10)
        return fetch(*args, **kwargs)

    async with app.run_test(size=(width, 30)) as pilot:
        await wait_for_editor(pilot, app)
        connection = await wait_for_value(
            pilot, lambda: app.connection, description="the app to connect"
        )
        bar = app.run_query_bar
        with (
            patch.object(harlequin.app, "fetch", slow_fetch),
            patch.object(connection, "query_progress", return_value=0.42),
        ):
            app.post_message(QuerySubmitted(queries=["select 1 as a;"], limit=None))
            try:
                await wait_for(
                    pilot,
                    lambda: not bar.progress_bar.has_class("hidden"),
                    description="the progress bar to show",
                    interval=0.05,
                )
                assert not app.sidebar_hidden
                assert bar.region.contains_region(bar.cancel_button.region)
                assert bar.region.contains_region(
                    bar.limit_input.region.crop_size((7, 1))
                )
                assert app.screen.region.contains_region(bar.cancel_button.region)
            finally:
                release.set()
            await wait_for(
                pilot,
                lambda: not bar.has_class("non-responsive"),
                description="the query to finish",
            )
