from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from app import create_app, db
from app.models import DimDate, DimMeasure, DimPerson, FactCheckupMeasurement, FactPersonCheckupSnapshot
from analytics.participation import build_participation_cohort
from research_app.cli import cli
from research_app.research_app import ResearchTUI


class TestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = ""
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "test"
    REAL_DATASET_NAME = "Mahidol Health Data"
    SYNTHETIC_DATASET_NAME = "Synthetic Health Data"
    MIN_CELL_SIZE = 5


class ResearchTUITestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        TestConfig.SQLALCHEMY_DATABASE_URI = f"sqlite:///{self.db_path}"
        self.app = create_app(TestConfig)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()

    def tearDown(self) -> None:
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        Path(self.db_path).unlink(missing_ok=True)

    def _seed_participation_dataset(self, *, previous_people: list[int], current_people: list[int]) -> None:
        db.session.add_all(
            [
                DimDate(date_key=20250115, checkup_year=2025, checkup_date=date(2025, 1, 15)),
                DimDate(date_key=20260115, checkup_year=2026, checkup_date=date(2026, 1, 15)),
            ]
        )
        db.session.add_all(
            [
                DimMeasure(measure_key=1, measure_code="BMI", measure_name="BMI", category="Anthropometric"),
                DimMeasure(measure_key=2, measure_code="LDL", measure_name="LDL", category="Laboratory"),
            ]
        )
        people = sorted(set(previous_people) | set(current_people))
        db.session.add_all(
            [
                DimPerson(
                    person_key=person_key,
                    cms_code=f"CMS{person_key:03d}",
                    employee_id=f"E{person_key:03d}",
                    full_name=f"Person {person_key}",
                    department="Ops" if person_key % 2 else "QA",
                )
                for person_key in people
            ]
        )
        snapshot_rows = []
        measurement_rows = []
        snapshot_key = 1
        fact_key = 1
        for person_key in previous_people:
            snapshot_rows.append(
                FactPersonCheckupSnapshot(
                    snapshot_key=snapshot_key,
                    person_key=person_key,
                    date_key=20250115,
                    age=30 + person_key,
                    bmi=20.0 + person_key,
                )
            )
            measurement_rows.append(
                FactCheckupMeasurement(
                    fact_key=fact_key,
                    person_key=person_key,
                    date_key=20250115,
                    measure_key=1,
                    value_numeric=100.0 + person_key,
                )
            )
            snapshot_key += 1
            fact_key += 1
        for person_key in current_people:
            snapshot_rows.append(
                FactPersonCheckupSnapshot(
                    snapshot_key=snapshot_key,
                    person_key=person_key,
                    date_key=20260115,
                    age=31 + person_key,
                    bmi=20.5 + person_key,
                )
            )
            measurement_rows.append(
                FactCheckupMeasurement(
                    fact_key=fact_key,
                    person_key=person_key,
                    date_key=20260115,
                    measure_key=1,
                    value_numeric=110.0 + person_key,
                )
            )
            snapshot_key += 1
            fact_key += 1
        db.session.add_all(snapshot_rows + measurement_rows)
        db.session.commit()

    def test_cli_command_is_registered(self) -> None:
        runner = CliRunner()
        result = runner.invoke(cli, ["--help"])
        self.assertEqual(result.exit_code, 0)
        self.assertIn("Run the standalone research CLI.", result.output)

    @patch("research_app.cli.launch_research_cli")
    def test_tui_starts(self, mock_run) -> None:
        runner = CliRunner()
        result = runner.invoke(cli)

        self.assertEqual(result.exit_code, 0)
        mock_run.assert_called_once()

    def test_missing_database_files_are_not_created(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            real_path = Path(tmpdir) / "real.db"
            app = ResearchTUI(real_database_path=real_path, synthetic_database_path=Path(tmpdir) / "synthetic.db")

            app.select_synthetic_database()

            self.assertFalse(real_path.exists())
            self.assertIn("Database file is unavailable.", app.render_screen())

    def test_cli_run_returns_summary_output(self) -> None:
        self._seed_participation_dataset(previous_people=[1, 2, 3, 4], current_people=[2, 3, 4, 5])
        app = ResearchTUI(
            real_database_path=Path(self.db_path),
            synthetic_database_path=Path(self.db_path),
        )

        output = app.run(dataset="real", mode="summary")

        self.assertIn("Dataset Summary", output)
        self.assertIn("Participants: 5", output)

    def test_correct_year_selection_and_counts(self) -> None:
        self._seed_participation_dataset(previous_people=[1, 2, 3, 4], current_people=[2, 3, 4, 5])
        app = ResearchTUI(
            real_database_path=Path(self.db_path),
            synthetic_database_path=Path(self.db_path),
        )

        app.select_real_database()
        app.action_participation()
        result = app.run_participation_analysis()

        self.assertIsNotNone(result)
        self.assertEqual(result["previous_year"], 2025)
        self.assertEqual(result["current_year"], 2026)
        self.assertEqual(result["previous_total_participants"], 4)
        self.assertEqual(result["current_total_participants"], 4)
        self.assertEqual(result["returner_count"], 3)
        self.assertEqual(result["new_participant_count"], 1)
        self.assertEqual(result["non_returner_count"], 1)
        self.assertEqual(result["return_rate"], 75.0)
        self.assertIn("New participants (newly observed participants): 1", app.render_screen())

    def test_run_updates_rendered_participation_output(self) -> None:
        self._seed_participation_dataset(previous_people=[1, 2, 3, 4], current_people=[2, 3, 4, 5])
        app = ResearchTUI(
            real_database_path=Path(self.db_path),
            synthetic_database_path=Path(self.db_path),
        )

        app.select_real_database()
        app.action_participation()
        app.run_participation_analysis()
        rendered = app.render_screen()

        self.assertIn("Participation Analysis", rendered)
        self.assertIn("Previous-year participants: 4", rendered)
        self.assertIn("Current-year participants: 4", rendered)
        self.assertIn("Returners: 3", rendered)
        self.assertIn("New participants (newly observed participants): 1", rendered)
        self.assertIn("Non-returners (observed only in the previous year): 1", rendered)
        self.assertIn("Return rate: 75.0%", rendered)

    def test_termtk_summary_updates_after_selecting_dataset(self) -> None:
        self._seed_participation_dataset(previous_people=[1, 2, 3, 4], current_people=[2, 3, 4, 5])
        app = ResearchTUI(
            real_database_path=Path(self.db_path),
            synthetic_database_path=Path(self.db_path),
        )

        app.select_real_database()

        self.assertIn("Dataset Summary", app.report_area.toPlainText())
        self.assertIn("Years: 2025-2026", app.report_area.toPlainText())
        self.assertIn("Participants: 5", app.report_area.toPlainText())

    def test_run_participation_analysis_uses_internal_analysis_app(self) -> None:
        self._seed_participation_dataset(previous_people=[1, 2, 3, 4], current_people=[2, 3, 4, 5])
        app = ResearchTUI(
            real_database_path=Path(self.db_path),
            synthetic_database_path=Path(self.db_path),
        )

        app.select_real_database()
        app.action_participation()
        result = app.run_participation_analysis()

        self.assertIsNotNone(result)
        self.assertEqual(app.participation_error, None)

    def test_invalid_year_order(self) -> None:
        self._seed_participation_dataset(previous_people=[1, 2, 3, 4], current_people=[2, 3, 4, 5])
        app = ResearchTUI(
            real_database_path=Path(self.db_path),
            synthetic_database_path=Path(self.db_path),
        )

        app.select_real_database()
        app.action_participation()
        app.participation_previous_year = 2026
        app.participation_current_year = 2025
        app.run_participation_analysis()

        self.assertEqual(app.participation_error, "Current year must be later than previous year.")
        self.assertIn("Error: Current year must be later than previous year.", app.render_screen())

    def test_unavailable_dataset(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            real_path = Path(tmpdir) / "real.db"
            app = ResearchTUI(real_database_path=real_path, synthetic_database_path=Path(tmpdir) / "synthetic.db")

            app.select_real_database()
            app.action_participation()
            app.run_participation_analysis()

            self.assertIn("Error: Database file is unavailable.", app.render_screen())
            self.assertIsNone(app.participation_result)

    def test_no_overlap_between_years(self) -> None:
        self._seed_participation_dataset(previous_people=[1, 2], current_people=[3, 4])
        cohort = build_participation_cohort(2025, 2026)

        self.assertEqual(cohort["returner_count"], 0)
        self.assertEqual(cohort["new_participant_count"], 2)
        self.assertEqual(cohort["non_returner_count"], 2)

    def test_all_participants_return(self) -> None:
        self._seed_participation_dataset(previous_people=[1, 2], current_people=[1, 2])
        cohort = build_participation_cohort(2025, 2026)

        self.assertEqual(cohort["returner_count"], 2)
        self.assertEqual(cohort["new_participant_count"], 0)
        self.assertEqual(cohort["non_returner_count"], 0)

    def test_tui_result_matches_existing_participation_service_output(self) -> None:
        self._seed_participation_dataset(previous_people=[1, 2, 3, 4], current_people=[2, 3, 4, 5])
        app = ResearchTUI(
            real_database_path=Path(self.db_path),
            synthetic_database_path=Path(self.db_path),
        )

        app.select_real_database()
        app.action_participation()
        app.run_participation_analysis()

        self.assertEqual(app.participation_result, build_participation_cohort(2025, 2026))


if __name__ == "__main__":
    unittest.main()
