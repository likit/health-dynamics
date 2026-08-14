from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from flask import Flask

from app import db
from app.health_dynamics.dataset_inspection import DatasetInspectionResult, inspect_dataset
from analytics.participation import build_participation_cohort

ViewMode = Literal["menu", "summary", "participation", "all"]


def resolve_research_database_paths(config: dict[str, object] | None = None) -> tuple[Path, Path]:
    config = config or {}
    real_value = config.get("REAL_DATABASE_PATH") or config.get("SQLALCHEMY_DATABASE_URI")
    synthetic_value = config.get("SYNTHETIC_DATABASE_PATH")

    real_path = _coerce_sqlite_path(real_value, fallback_name="health_dynamics.db")
    synthetic_path = _coerce_path(synthetic_value, fallback_name="health_dynamics_synthetic.db")
    return real_path, synthetic_path


def resolve_research_dataset_names(config: dict[str, object] | None = None) -> tuple[str, str]:
    config = config or {}
    real_dataset_name = str(config.get("REAL_DATASET_NAME") or "Mahidol Health Data")
    synthetic_dataset_name = str(config.get("SYNTHETIC_DATASET_NAME") or "Synthetic Health Data")
    return real_dataset_name, synthetic_dataset_name


def _coerce_path(value: object | None, *, fallback_name: str) -> Path:
    if isinstance(value, Path):
        return value
    if isinstance(value, str) and value.strip():
        return Path(value).expanduser().resolve()
    return Path.cwd() / fallback_name


def _coerce_sqlite_path(value: object | None, *, fallback_name: str) -> Path:
    if isinstance(value, Path):
        return value
    if isinstance(value, str) and value.startswith("sqlite:///"):
        return Path(value.removeprefix("sqlite:///")).expanduser().resolve()
    return _coerce_path(value, fallback_name=fallback_name)


@dataclass(frozen=True)
class ParticipationSelection:
    previous_index: int
    current_index: int


class _TextBuffer:
    def __init__(self, text: str = "") -> None:
        self._text = text

    def setText(self, text: str) -> None:
        self._text = str(text)

    def text(self) -> str:
        return self._text

    def toPlainText(self) -> str:
        return self._text


class ResearchApp:
    TITLE = "Health Dynamics Research"

    def __init__(
        self,
        *,
        real_database_path: Path,
        synthetic_database_path: Path,
        real_dataset_name: str = "Mahidol Health Data",
        synthetic_dataset_name: str = "Synthetic Health Data",
        minimum_cell_size: int = 5,
    ) -> None:
        self.real_database_path = Path(real_database_path)
        self.synthetic_database_path = Path(synthetic_database_path)
        self.real_dataset_name = real_dataset_name
        self.synthetic_dataset_name = synthetic_dataset_name
        self.minimum_cell_size = minimum_cell_size

        self.selected_database_info: DatasetInspectionResult | None = None
        self.view_mode: ViewMode = "menu"
        self.participation_previous_year: int | None = None
        self.participation_current_year: int | None = None
        self.participation_result: dict | None = None
        self.participation_error: str | None = None
        self._selection: ParticipationSelection | None = None
        self._analysis_app: Flask | None = None
        self._analysis_app_path: Path | None = None
        self.selected_department: str | None = None

        self.title_text = self.TITLE
        self.instructions_text = "Select a dataset, inspect the dataset, and run participation analysis."
        self.status_text = ""
        self.previous_year_text = ""
        self.current_year_text = ""
        self.note_text = ""
        self.output_text = ""

        self.title_label = _TextBuffer(self.TITLE)
        self.subtitle_label = _TextBuffer("Standalone research CLI with dataset inspection and participation analysis.")
        self.status_label = _TextBuffer("No dataset selected.")
        self.dataset_details_label = _TextBuffer("Select a dataset to inspect its summary.")
        self.year_summary_label = _TextBuffer("Years: -")
        self.available_years_label = _TextBuffer("Available years: -")
        self.selection_label = _TextBuffer("Selected pair: unavailable")
        self.note_label = _TextBuffer("")
        self.error_label = _TextBuffer("")
        self.report_area = _TextBuffer("")
        self.help_label = _TextBuffer("Use CLI options to select a dataset and output mode.")

        self.refresh_view()

    @property
    def available_participation_years(self) -> tuple[int, ...]:
        if self.selected_database_info is None:
            return ()
        return self.selected_database_info.available_checkup_years

    def select_real_database(self) -> None:
        self._select_database(
            database_path=self.real_database_path,
            dataset_name=self.real_dataset_name,
            dataset_type="REAL",
        )

    def action_select_real(self) -> None:
        self.select_real_database()

    def select_synthetic_database(self) -> None:
        self._select_database(
            database_path=self.synthetic_database_path,
            dataset_name=self.synthetic_dataset_name,
            dataset_type="SYNTHETIC",
        )

    def action_select_synthetic(self) -> None:
        self.select_synthetic_database()

    def _select_database(self, *, database_path: Path, dataset_name: str, dataset_type: str) -> None:
        self.selected_database_info = inspect_dataset(
            database_path,
            dataset_name=dataset_name,
            dataset_type=dataset_type,
        )
        self.participation_result = None
        self.participation_error = None
        self.view_mode = "summary"

        if self.selected_database_info.is_available and len(self.available_participation_years) >= 2:
            self._initialize_default_year_pair()
        else:
            self._selection = None
            self.participation_previous_year = None
            self.participation_current_year = None

        self.refresh_view()

    def _initialize_default_year_pair(self) -> None:
        years = self.available_participation_years
        if len(years) < 2:
            self._selection = None
            self.participation_previous_year = None
            self.participation_current_year = None
            return

        self._selection = ParticipationSelection(len(years) - 2, len(years) - 1)
        self._apply_year_selection()

    def _apply_year_selection(self) -> None:
        years = self.available_participation_years
        if self._selection is None or len(years) < 2:
            self.participation_previous_year = None
            self.participation_current_year = None
            return

        previous_index = max(0, min(self._selection.previous_index, len(years) - 2))
        current_index = previous_index + 1
        self._selection = ParticipationSelection(previous_index, current_index)
        self.participation_previous_year = years[previous_index]
        self.participation_current_year = years[current_index]

    def set_participation_years(self, previous_year: int, current_year: int) -> None:
        years = self.available_participation_years
        if previous_year not in years:
            self.participation_error = "Previous year must be one of the available years."
            self.refresh_view()
            return
        if current_year not in years:
            self.participation_error = "Current year must be one of the available years."
            self.refresh_view()
            return
        if current_year <= previous_year:
            self.participation_error = "Current year must be later than previous year."
            self.refresh_view()
            return

        self.participation_previous_year = previous_year
        self.participation_current_year = current_year
        self._selection = None
        self.participation_error = None
        self.refresh_view()

    def action_participation(self) -> None:
        self.participation_error = None
        self.participation_result = None
        self.view_mode = "participation"

        if self.selected_database_info is None:
            self.participation_error = "Select a database first."
        elif not self.selected_database_info.is_available:
            self.participation_error = self.selected_database_info.error_message or "Database file is unavailable."
        elif len(self.available_participation_years) < 2:
            self.participation_error = "Participation analysis requires at least two available years."
        elif self._selection is None:
            self._initialize_default_year_pair()

        self.refresh_view()

    def action_back(self) -> None:
        self.participation_result = None
        self.participation_error = None
        self.selected_database_info = None
        self.view_mode = "menu"
        self._selection = None
        self.participation_previous_year = None
        self.participation_current_year = None
        self.refresh_view()

    def action_run_participation_analysis(self) -> dict | None:
        return self._run_participation_analysis()

    def run_participation_analysis(self) -> dict | None:
        return self._run_participation_analysis()

    def _run_participation_analysis(self) -> dict | None:
        if self.selected_database_info is None:
            self.participation_error = "Select a database first."
            self.participation_result = None
            self.refresh_view()
            return None

        if not self.selected_database_info.is_available:
            self.participation_error = self.selected_database_info.error_message or "Database file is unavailable."
            self.participation_result = None
            self.refresh_view()
            return None

        years = self.available_participation_years
        if len(years) < 2:
            self.participation_error = "Participation analysis requires at least two available years."
            self.participation_result = None
            self.refresh_view()
            return None

        if self.participation_previous_year is None or self.participation_current_year is None:
            self._initialize_default_year_pair()

        previous_year = cast(int, self.participation_previous_year)
        current_year = cast(int, self.participation_current_year)
        if current_year <= previous_year:
            self.participation_error = "Current year must be later than previous year."
            self.participation_result = None
            self.refresh_view()
            return None

        analysis_engine = None
        try:
            analysis_app = self._analysis_app_for_selected_database()
            with analysis_app.app_context():
                analysis_engine = db.engine
                cohort = build_participation_cohort(previous_year, current_year, department=self.selected_department)
        except Exception as exc:  # noqa: BLE001
            self.participation_error = f"Participation analysis failed: {exc}"
            self.participation_result = None
            self.refresh_view()
            return None
        finally:
            db.session.remove()
            if analysis_engine is not None:
                analysis_engine.dispose()

        self.participation_result = cohort
        self.participation_error = None
        self.refresh_view()
        return cohort

    def _analysis_app_for_selected_database(self) -> Flask:
        if self.selected_database_info is None:
            raise RuntimeError("No database selected.")

        database_path = self.selected_database_info.database_path
        if self._analysis_app is not None and self._analysis_app_path == database_path:
            return self._analysis_app

        analysis_app = Flask("research_app")
        analysis_app.config.update(
            {
                "SECRET_KEY": "research-app",
                "SQLALCHEMY_TRACK_MODIFICATIONS": False,
                "MIN_CELL_SIZE": self.minimum_cell_size,
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path}",
            }
        )
        db.init_app(analysis_app)
        self._analysis_app = analysis_app
        self._analysis_app_path = database_path
        return analysis_app

    def run(
        self,
        *,
        dataset: str = "real",
        mode: ViewMode = "summary",
        previous_year: int | None = None,
        current_year: int | None = None,
        department: str | None = None,
    ) -> str:
        self._select_dataset_from_choice(dataset)
        self.view_mode = mode
        if department is not None:
            self.selected_department = department
        else:
            self.selected_department = None

        summary_text = self.render_dataset_summary_text()
        if mode == "summary":
            self.output_text = summary_text
        elif mode == "participation":
            self.action_participation()
            if previous_year is not None and current_year is not None:
                self.set_participation_years(previous_year, current_year)
            self.run_participation_analysis()
        elif mode == "all":
            self.action_participation()
            if previous_year is not None and current_year is not None:
                self.set_participation_years(previous_year, current_year)
            self.run_participation_analysis()
            self.output_text = summary_text + "\n\n" + self.render_participation_text()
        self.refresh_view()
        return self.render_screen()

    def _select_dataset_from_choice(self, dataset: str) -> None:
        normalized = dataset.strip().lower()
        if normalized in {"real", "r"}:
            self.select_real_database()
            return
        if normalized in {"synthetic", "s"}:
            self.select_synthetic_database()
            return
        self.selected_database_info = DatasetInspectionResult(
            dataset_name="Unknown dataset",
            dataset_type="UNKNOWN",
            database_filename="",
            database_path=Path(),
            status="error",
            error_message=f"Unknown dataset selection: {dataset}",
        )
        self.refresh_view()

    def render_screen(self) -> str:
        parts = [
            self.title_text,
            self.instructions_text,
            self.status_text,
            self.previous_year_text,
            self.current_year_text,
            self.note_text,
            self.output_text,
        ]
        return "\n\n".join(part for part in parts if part)

    def render_dataset_summary_text(self) -> str:
        info = self.selected_database_info
        if info is None:
            return "No dataset selected."

        if info.is_unavailable or info.is_error:
            return (
                f"Dataset Summary\n\n"
                f"Name: {info.dataset_name}\n"
                f"Type: {info.dataset_type}\n"
                f"File: {info.database_filename}\n\n"
                f"Error: {info.error_message}"
            )

        return (
            f"Dataset Summary\n\n"
            f"Name: {info.dataset_name}\n"
            f"Type: {info.dataset_type}\n"
            f"File: {info.database_filename}\n"
            f"Years: {_format_years(info.available_checkup_years)}\n"
            f"Participants: {info.unique_participants}\n"
            f"Health-check records: {info.health_check_records}\n\n"
            f"Indicators:\n"
            f"{', '.join(info.available_indicators) if info.available_indicators else '-'}"
        )

    def render_participation_text(self) -> str:
        if self.participation_error is not None:
            return f"Error: {self.participation_error}"

        if self.participation_result is None:
            return "Run the analysis to see the cohort summary."

        result = self.participation_result
        return (
            "Participation Analysis\n\n"
            f"Previous-year participants: {result['previous_total_participants']}\n"
            f"Current-year participants: {result['current_total_participants']}\n"
            f"Returners: {result['returner_count']}\n"
            f"New participants (newly observed participants): {result['new_participant_count']}\n"
            f"Non-returners (observed only in the previous year): {result['non_returner_count']}\n"
            f"Return rate: {result['return_rate']:.1f}%"
        )

    def refresh_view(self) -> None:
        if self.selected_database_info is None:
            self.status_text = "No dataset selected."
            self.output_text = self._menu_text()
        else:
            self.status_text = (
                f"Selected dataset: {self.selected_database_info.dataset_name} "
                f"({self.selected_database_info.dataset_type})"
            )
            if self.view_mode == "participation":
                self.output_text = self.render_participation_text()
            elif self.view_mode == "all":
                self.output_text = self.render_dataset_summary_text()
                if self.participation_result is not None or self.participation_error is not None:
                    self.output_text = self.output_text + "\n\n" + self.render_participation_text()
            else:
                self.output_text = self.render_dataset_summary_text()

        years = self.available_participation_years
        if self.participation_previous_year is not None and self.participation_current_year is not None:
            self.previous_year_text = f"Previous year: {self.participation_previous_year}"
            self.current_year_text = f"Current year: {self.participation_current_year}"
        elif years:
            self.previous_year_text = f"Available years: {_format_years(years)}"
            self.current_year_text = ""
        else:
            self.previous_year_text = ""
            self.current_year_text = ""

        if self.view_mode == "participation":
            self.note_text = (
                "Non-returners are observed only in the previous year. "
                "New participants are newly observed participants; the app does not infer employment changes."
            )
        elif self.view_mode == "summary":
            self.note_text = "Select participation mode to compare two consecutive available years."
        elif self.view_mode == "all":
            self.note_text = "This CLI prints the dataset summary and participation analysis together."
        else:
            self.note_text = "Select a dataset to inspect its summary before running participation analysis."

        self._sync_buffers()

    def _sync_buffers(self) -> None:
        self.title_label.setText(self.title_text)
        self.subtitle_label.setText("Standalone research CLI with dataset inspection and participation analysis.")
        self.status_label.setText(self.status_text)
        self.dataset_details_label.setText(self._dataset_details_text())
        self.year_summary_label.setText(self._year_summary_text())
        self.available_years_label.setText(
            f"Available years: {_format_years(self.available_participation_years)}"
            if self.available_participation_years
            else "Available years: -"
        )
        self.selection_label.setText(self._selection_text())
        self.note_label.setText(self.note_text)
        self.error_label.setText(f"Error: {self.participation_error}" if self.participation_error else "")
        self.report_area.setText(self.output_text)
        self.help_label.setText(self._footer_text())

    def _selection_text(self) -> str:
        if self.participation_previous_year is not None and self.participation_current_year is not None:
            return f"Selected pair: {self.participation_previous_year} -> {self.participation_current_year}"
        if self.available_participation_years:
            return "Selected pair: not set"
        return "Selected pair: unavailable"

    def _dataset_details_text(self) -> str:
        info = self.selected_database_info
        if info is None:
            return "Select a dataset to inspect its summary."
        if not info.is_available:
            return f"{info.dataset_name} ({info.dataset_type}) - {info.error_message}"
        years = _format_years(info.available_checkup_years)
        return f"{info.dataset_name} ({info.dataset_type}) | File: {info.database_filename} | Years: {years}"

    def _year_summary_text(self) -> str:
        if self.participation_previous_year is not None and self.participation_current_year is not None:
            return f"Years: previous={self.participation_previous_year}, current={self.participation_current_year}"
        years = self.available_participation_years
        if years:
            return f"Years: {_format_years(years)}"
        return "Years: -"

    def _footer_text(self) -> str:
        if self.view_mode == "participation":
            return "dataset=real|synthetic  mode=participation  years=YYYY YYYY  department=NAME"
        if self.view_mode == "summary":
            return "dataset=real|synthetic  mode=summary"
        if self.view_mode == "all":
            return "dataset=real|synthetic  mode=all  years=YYYY YYYY  department=NAME"
        return "dataset=real|synthetic  mode=summary|participation|all"

    def _menu_text(self) -> str:
        return (
            "Choose a database to inspect.\n\n"
            "The CLI can print:\n"
            "- a dataset summary\n"
            "- a participation cohort summary\n"
            "- both outputs together"
        )

    def _select_dataset(self, dataset: str) -> None:
        self._select_dataset_from_choice(dataset)


def _format_years(years: tuple[int, ...]) -> str:
    if not years:
        return "-"
    if len(years) == 1:
        return str(years[0])

    sorted_years = sorted(years)
    ranges: list[str] = []
    start = sorted_years[0]
    end = start
    for year in sorted_years[1:]:
        if year == end + 1:
            end = year
            continue
        ranges.append(_format_year_range(start, end))
        start = end = year
    ranges.append(_format_year_range(start, end))
    return ", ".join(ranges)


def _format_year_range(start: int, end: int) -> str:
    if start == end:
        return str(start)
    return f"{start}-{end}"


def launch_research_cli(
    *,
    config: dict[str, object] | None = None,
    dataset: str = "real",
    mode: ViewMode = "summary",
    previous_year: int | None = None,
    current_year: int | None = None,
    department: str | None = None,
) -> ResearchApp:
    real_path, synthetic_path = resolve_research_database_paths(config)
    real_dataset_name, synthetic_dataset_name = resolve_research_dataset_names(config)
    app = ResearchApp(
        real_database_path=real_path,
        synthetic_database_path=synthetic_path,
        real_dataset_name=real_dataset_name,
        synthetic_dataset_name=synthetic_dataset_name,
        minimum_cell_size=int((config or {}).get("MIN_CELL_SIZE") or 5),
    )
    app.run(
        dataset=dataset,
        mode=mode,
        previous_year=previous_year,
        current_year=current_year,
        department=department,
    )
    return app


launch_research_tui = launch_research_cli
ResearchTUI = ResearchApp
