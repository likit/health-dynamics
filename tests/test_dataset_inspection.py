from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from app.health_dynamics.dataset_inspection import inspect_dataset


class DatasetInspectionTestCase(unittest.TestCase):
    def _seed_dataset(self, db_path: Path) -> None:
        connection = sqlite3.connect(db_path)
        try:
            connection.executescript(
                """
                CREATE TABLE dim_date (
                    date_key INTEGER PRIMARY KEY,
                    checkup_year INTEGER NOT NULL,
                    checkup_date TEXT NOT NULL
                );
                CREATE TABLE dim_measure (
                    measure_key INTEGER PRIMARY KEY,
                    measure_code TEXT NOT NULL,
                    measure_name TEXT NOT NULL,
                    category TEXT,
                    unit TEXT
                );
                CREATE TABLE dim_person (
                    person_key INTEGER PRIMARY KEY,
                    cms_code TEXT NOT NULL,
                    employee_id TEXT,
                    full_name TEXT NOT NULL,
                    department TEXT
                );
                CREATE TABLE fact_person_checkup_snapshot (
                    snapshot_key INTEGER PRIMARY KEY,
                    person_key INTEGER NOT NULL,
                    date_key INTEGER NOT NULL,
                    age INTEGER,
                    bmi REAL
                );
                CREATE TABLE fact_checkup_measurement (
                    fact_key INTEGER PRIMARY KEY,
                    person_key INTEGER NOT NULL,
                    date_key INTEGER NOT NULL,
                    measure_key INTEGER NOT NULL,
                    value_numeric REAL
                );
                """
            )
            connection.executemany(
                "INSERT INTO dim_date (date_key, checkup_year, checkup_date) VALUES (?, ?, ?)",
                [
                    (20210115, 2021, date(2021, 1, 15).isoformat()),
                    (20220115, 2022, date(2022, 1, 15).isoformat()),
                ],
            )
            connection.executemany(
                "INSERT INTO dim_measure (measure_key, measure_code, measure_name, category, unit) VALUES (?, ?, ?, ?, ?)",
                [
                    (1, "LDL", "LDL", "Laboratory", None),
                    (2, "BMI", "BMI", "Anthropometric", None),
                    (3, "AST", "AST", "Laboratory", None),
                ],
            )
            connection.executemany(
                "INSERT INTO dim_person (person_key, cms_code, employee_id, full_name, department) VALUES (?, ?, ?, ?, ?)",
                [
                    (1, "CMS001", "E001", "One", "Ops"),
                    (2, "CMS002", "E002", "Two", "QA"),
                    (3, "CMS003", "E003", "Three", "Ops"),
                ],
            )
            connection.executemany(
                "INSERT INTO fact_person_checkup_snapshot (snapshot_key, person_key, date_key, age, bmi) VALUES (?, ?, ?, ?, ?)",
                [
                    (1, 1, 20210115, 31, 30.0),
                    (2, 1, 20210115, 31, 30.0),
                    (3, 2, 20210115, 35, 24.0),
                    (4, 3, 20210115, 44, 27.0),
                ],
            )
            connection.executemany(
                "INSERT INTO fact_checkup_measurement (fact_key, person_key, date_key, measure_key, value_numeric) VALUES (?, ?, ?, ?, ?)",
                [
                    (1, 1, 20210115, 1, 120.0),
                    (2, 2, 20210115, 2, 30.5),
                    (3, 1, 20220115, 3, 35.0),
                    (4, 3, 20220115, 1, 118.0),
                ],
            )
            connection.commit()
        finally:
            connection.close()

    def test_available_year_detection_unique_participant_count_and_indicators(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "dataset.db"
            self._seed_dataset(db_path)

            result = inspect_dataset(db_path, dataset_name="Mahidol Health Data", dataset_type="REAL")

            self.assertTrue(result.is_available)
            self.assertEqual(result.available_checkup_years, (2021, 2022))
            self.assertEqual(result.unique_participants, 3)
            self.assertEqual(result.health_check_records, 3)
            self.assertEqual(result.available_indicators, ("AST", "BMI", "LDL"))

    def test_unavailable_database_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "missing.db"

            result = inspect_dataset(db_path, dataset_name="Synthetic Health Data", dataset_type="SYNTHETIC")

            self.assertTrue(result.is_unavailable)
            self.assertFalse(db_path.exists())
            self.assertEqual(result.error_message, "Database file is unavailable.")

    def test_no_database_file_is_created_during_inspection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "missing.db"

            inspect_dataset(db_path, dataset_name="Mahidol Health Data", dataset_type="REAL")

            self.assertFalse(db_path.exists())

    def test_incompatible_database_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "broken.db"
            connection = sqlite3.connect(db_path)
            try:
                connection.execute("CREATE TABLE unrelated_table (id INTEGER PRIMARY KEY)")
                connection.commit()
            finally:
                connection.close()

            result = inspect_dataset(db_path, dataset_name="Mahidol Health Data", dataset_type="REAL")

            self.assertTrue(result.is_error)
            self.assertIn("Missing tables", result.error_message or "")


if __name__ == "__main__":
    unittest.main()
