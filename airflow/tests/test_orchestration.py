import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from airflow.sdk.definitions.timetables.simple import NullTimetable

sys.path.insert(0, "/opt/airflow/dags")

import geodatalab_tasks
from ingestions_et_dbt import dag
from premiere_ingestion import dag as premiere_ingestion


class SourceCheckTests(unittest.TestCase):
    def test_http_failure_is_reported_for_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "source.json"
            config.write_text(
                json.dumps(
                    {
                        "source": {
                            "type": "http",
                            "location": "https://example.test/data",
                        }
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch.object(geodatalab_tasks, "Path", return_value=Path(directory)),
                patch.object(geodatalab_tasks.requests, "head") as head,
            ):
                head.return_value.raise_for_status.side_effect = requests.HTTPError(
                    "unavailable"
                )
                with self.assertRaises(requests.HTTPError):
                    geodatalab_tasks.verifier_source.function("source.json")
                head.assert_called_once_with(
                    "https://example.test/data", allow_redirects=True, timeout=30
                )

    def test_non_http_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "source.json"
            config.write_text(
                json.dumps({"source": {"type": "local"}}), encoding="utf-8"
            )
            with (
                patch.object(geodatalab_tasks, "Path", return_value=Path(directory)),
                patch.object(geodatalab_tasks.requests, "head") as head,
            ):
                with self.assertRaisesRegex(ValueError, "Unsupported source type"):
                    geodatalab_tasks.verifier_source.function("source.json")
                head.assert_not_called()


class PipelineTests(unittest.TestCase):
    def test_premiere_ingestion_is_manual(self):
        self.assertIsInstance(premiere_ingestion.timetable, NullTimetable)

    def test_dbt_waits_for_both_sequential_ingestions(self):
        self.assertEqual(
            dag.get_task("ingestion_gaz").upstream_task_ids, {"verifier_gaz"}
        )
        self.assertEqual(
            dag.get_task("verifier_gaz").upstream_task_ids, {"ingestion_chaleur"}
        )
        self.assertEqual(
            dag.get_task("construire_et_tester_staging").upstream_task_ids,
            {"ingestion_gaz"},
        )
        self.assertEqual(dag.get_task("ingestion_gaz").retries, 0)

    def test_ingestion_uses_postgres_container_port(self):
        environment = dag.get_task("ingestion_gaz").environment
        self.assertEqual(environment["POSTGRES_PORT"], "5432")


if __name__ == "__main__":
    unittest.main()
