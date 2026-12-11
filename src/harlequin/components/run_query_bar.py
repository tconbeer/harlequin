from __future__ import annotations

import math
from typing import Callable, Union

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.timer import Timer
from textual.validation import Integer
from textual.widget import Widget
from textual.widgets import Button, Checkbox, Input, ProgressBar

DEFAULT_LIMIT = 500
"""What the limit input offers, unchecked, when nothing configured a limit."""

PROGRESS_POLL_SECONDS = 0.25
"""How often a running query is asked how far along it is."""

MAX_PROGRESS_FAILURES = 5
"""How many polls in a row may raise before a query stops being polled."""


class RunQueryBar(Horizontal):
    def __init__(
        self,
        *children: Widget,
        name: Union[str, None] = None,
        id: Union[str, None] = None,  # noqa
        classes: Union[str, None] = None,
        disabled: bool = False,
        query_limit: int | None = None,
        show_cancel_button: bool = False,
        query_progress: Callable[[], float | None] | None = None,
    ) -> None:
        self.query_limit = query_limit
        """The limit `--limit` configured, in force from the first query.

        None leaves the box unchecked, which is a full fetch.
        """

        self.show_cancel_button = show_cancel_button
        self.query_progress = query_progress
        """Returns the running query's progress, from 0.0 to 1.0, or None.

        None, as the argument, shows no progress bar. Called on a worker thread.
        """

        self._progress_timer: Timer | None = None
        self._progress_generation = 0
        """Counts queries, so a poll that outlives its query is recognized."""
        self._polling_generation: int | None = None
        self._progress_failures = 0
        self.progress_bar = ProgressBar(
            total=1, show_eta=False, id="query_progress", classes="hidden"
        )
        super().__init__(
            *children, name=name, id=id, classes=classes, disabled=disabled
        )

    def compose(self) -> ComposeResult:
        self.transaction_button = Button(
            "Tx: Auto", id="transaction_button", classes="hidden"
        )
        self.transaction_button.tooltip = "Click to change modes"
        self.commit_button = Button("🡅", id="commit_button", classes="hidden")
        self.commit_button.tooltip = "Commit transaction"
        self.rollback_button = Button("⮌", id="rollback_button", classes="hidden")
        self.rollback_button.tooltip = "Roll back transaction"
        self.limit_checkbox = Checkbox(
            "Limit ", value=self.query_limit is not None, id="limit_checkbox"
        )
        # an initial value posts Changed, whose handler would check the box for
        # the number offered when nothing configured a limit
        with self.prevent(Input.Changed):
            self.limit_input = Input(
                str(
                    self.query_limit if self.query_limit is not None else DEFAULT_LIMIT
                ),
                id="limit_input",
                validators=Integer(
                    minimum=0,
                    failure_description="Please enter a whole number of rows.",
                ),
            )
        self.run_button = Button("Run Query", id="run_query")
        self.cancel_button = Button("Cancel Query", id="cancel_query")
        self.cancel_button.add_class("hidden")
        with Horizontal(id="transaction_buttons"):
            yield self.transaction_button
            yield self.commit_button
            yield self.rollback_button
        with Horizontal(id="run_buttons"):
            yield self.progress_bar
            yield self.limit_checkbox
            yield self.limit_input
            yield self.run_button
            yield self.cancel_button

    def on_mount(self) -> None:
        if self.app.is_headless:
            self.limit_input.cursor_blink = False

    @on(Input.Changed, "#limit_input")
    def handle_new_limit_value(self, message: Input.Changed) -> None:
        """
        check and uncheck the box for valid/invalid input
        """
        if (
            message.input.value
            and message.validation_result
            and message.validation_result.is_valid
        ):
            self.limit_checkbox.value = True
        else:
            self.limit_checkbox.value = False

    @property
    def limit_value(self) -> int | None:
        if not self.limit_checkbox.value or not self.limit_input.is_valid:
            return None
        try:
            return int(self.limit_input.value)
        except ValueError:
            return None

    def set_not_responsive(self) -> None:
        self.add_class("non-responsive")
        self._progress_generation += 1
        self._progress_failures = 0
        self.progress_bar.add_class("hidden")
        if self.query_progress is not None and self._progress_timer is None:
            self._progress_timer = self.set_interval(
                PROGRESS_POLL_SECONDS, self._poll_progress
            )
        if self.show_cancel_button:
            with self.app.batch_update():
                self.run_button.add_class("hidden")
                self.cancel_button.remove_class("hidden")

    def set_responsive(self) -> None:
        self.remove_class("non-responsive")
        self._progress_generation += 1
        self._stop_polling_progress()
        if self.show_cancel_button:
            with self.app.batch_update():
                self.run_button.remove_class("hidden")
                self.cancel_button.add_class("hidden")

    def _stop_polling_progress(self) -> None:
        if self._progress_timer is not None:
            self._progress_timer.stop()
            self._progress_timer = None
        self.progress_bar.add_class("hidden")

    def _poll_progress(self) -> None:
        generation = self._progress_generation
        if self._polling_generation != generation:
            self._polling_generation = generation
            self._fetch_progress(generation)

    @work(thread=True, exit_on_error=False, group="query_progress")
    def _fetch_progress(self, generation: int) -> None:
        """Asks the adapter for progress, which may block, off the main thread."""
        try:
            if self.query_progress is None:
                return
            try:
                progress = self.query_progress()
            except Exception:
                self.app.call_from_thread(self._progress_failed, generation)
                return
            if not (isinstance(progress, (int, float)) and math.isfinite(progress)):
                progress = None
            self.app.call_from_thread(self._show_progress, generation, progress)
        finally:
            if self._polling_generation == generation:
                self._polling_generation = None

    def _progress_failed(self, generation: int) -> None:
        if generation != self._progress_generation:
            return
        self.progress_bar.add_class("hidden")
        self._progress_failures += 1
        if self._progress_failures >= MAX_PROGRESS_FAILURES:
            self._stop_polling_progress()

    def _show_progress(self, generation: int, progress: float | None) -> None:
        if generation != self._progress_generation:
            return
        self._progress_failures = 0
        if progress is None or self._progress_timer is None:
            self.progress_bar.add_class("hidden")
        else:
            self.progress_bar.update(progress=min(max(progress, 0.0), 1.0))
            self.progress_bar.remove_class("hidden")
