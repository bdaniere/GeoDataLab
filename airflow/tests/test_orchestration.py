import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import requests
from airflow.sdk import DAG

sys.path.insert(0, "/opt/airflow/dags")

import backup_database
import full_pipeline
import geodatalab_tasks
import geoserver_publish
import ingestion_batch
from dbt_build import dag as dbt_build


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
                    geodatalab_tasks.check_source.function("source.json")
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
                    geodatalab_tasks.check_source.function("source.json")
                head.assert_not_called()

    def test_changed_configuration_is_rejected_before_http_request(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "source.json"
            config.write_text('{"source": {"type": "http"}}', encoding="utf-8")
            with (
                patch.object(geodatalab_tasks, "Path", return_value=Path(directory)),
                patch.object(geodatalab_tasks.requests, "head") as head,
                self.assertRaisesRegex(ValueError, "Configuration changed"),
            ):
                geodatalab_tasks.check_source.function("source.json", "wrong")
            head.assert_not_called()


class ParallelIngestionTests(unittest.TestCase):
    def test_all_configuration_files_have_separate_imports(self):
        files = list(Path("/opt/airflow/ingestion-config").glob("*.json"))
        dag = ingestion_batch.dag
        self.assertTrue(files)
        self.assertEqual(len(dag.tasks), 2 * len(files) + 1)
        for path in files:
            with self.subTest(path=path):
                task = dag.get_task(f"ingestion_{path.stem}")
                self.assertEqual(task.pool_slots, 1)
                self.assertIn(f"verifier_{path.stem}", task.upstream_task_ids)
                self.assertIn(
                    hashlib.sha256(path.read_bytes()).hexdigest(), task.command
                )
        self.assertEqual(dag.max_active_tasks, 2)
        self.assertEqual(dag.get_task("preparer_ingestions").pool_slots, 2)

    def test_potentially_overlapping_destinations_are_serialized(self):
        with DAG(
            dag_id="test_collision", start_date=datetime(2026, 1, 1), schedule=None
        ) as dag:
            ingestion_batch.create_ingestion_tasks(
                geodatalab_tasks.prepare_ingestions(),
                [
                    ("first.json", "source", "a"),
                    ("second.json", "source_layer", "b"),
                    ("other.json", "different", "c"),
                ],
            )
        self.assertIn(
            "ingestion_first", dag.get_task("ingestion_second").upstream_task_ids
        )
        self.assertNotIn(
            "ingestion_first", dag.get_task("ingestion_other").upstream_task_ids
        )

    def test_empty_configuration_directory_is_rejected(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            self.assertRaisesRegex(ValueError, "Aucune configuration"),
        ):
            ingestion_batch.configurations(Path(directory))


class PipelineTests(unittest.TestCase):
    def test_full_pipeline_waits_for_every_import_before_build_and_backup(self):
        pipeline = full_pipeline.dag
        files = list(Path("/opt/airflow/ingestion-config").glob("*.json"))
        build = pipeline.get_task("construire_et_tester_dbt")
        self.assertEqual(
            build.upstream_task_ids, {f"ingestion_{path.stem}" for path in files}
        )
        self.assertEqual(build.command, ["build"])
        self.assertEqual(build.trigger_rule, "all_success")
        backup = pipeline.get_task("backup_database")
        self.assertEqual(backup.upstream_task_ids, {build.task_id})
        self.assertEqual(backup.trigger_rule, "all_success")
        self.assertEqual(backup.pool, "geodatalab_pipeline")
        self.assertEqual(backup.pool_slots, 2)
        self.assertEqual(pipeline.max_active_tasks, 2)
        publication = pipeline.get_task("publier_geoserver")
        self.assertEqual(publication.upstream_task_ids, {build.task_id})
        self.assertEqual(publication.trigger_rule, "all_success")
        self.assertEqual(publication.pool, "geodatalab_pipeline")
        self.assertEqual(publication.pool_slots, 2)
        self.assertNotIn(publication.task_id, backup.upstream_task_ids)
        self.assertEqual(
            build.downstream_task_ids, {backup.task_id, publication.task_id}
        )

    def test_full_dbt_build_runs_independently_with_pipeline_lock(self):
        task = dbt_build.get_task("construire_et_tester_dbt")
        self.assertEqual(task.command, ["build"])
        self.assertEqual(len(dbt_build.tasks), 2)
        self.assertEqual(task.upstream_task_ids, set())
        self.assertEqual(task.pool, "geodatalab_pipeline")
        self.assertEqual(task.pool_slots, 2)
        self.assertEqual(task.retries, 0)
        self.assertEqual(
            task.entrypoint, ["python", "/usr/config/dbt/run_with_env.py"]
        )
        publication = dbt_build.get_task("publier_geoserver")
        self.assertEqual(publication.upstream_task_ids, {task.task_id})
        self.assertEqual(publication.trigger_rule, "all_success")
        self.assertEqual(publication.environment["POSTGRES_PORT"], "5432")
        self.assertNotIn("GEOSERVER_ADMIN_PASSWORD", publication.environment)
        self.assertNotEqual(publication.image, task.image)
        self.assertEqual(publication.image, "ci-geoserver-publish:latest")
        self.assertEqual(publication.retries, 0)

    def test_publication_can_run_manually_without_dbt(self):
        dag = geoserver_publish.dag
        self.assertEqual(len(dag.tasks), 1)
        task = dag.get_task("publier_geoserver")
        self.assertEqual(task.upstream_task_ids, set())
        self.assertEqual(task.image, "ci-geoserver-publish:latest")
        self.assertEqual(task.pool, "geodatalab_pipeline")
        self.assertEqual(task.pool_slots, 2)

    def test_ingestion_uses_postgres_container_port(self):
        ingestion = ingestion_batch.dag.get_task(
            "ingestion_consommation_gaz_iris_2025"
        )
        environment = ingestion.environment
        self.assertEqual(environment["POSTGRES_PORT"], "5432")
        self.assertEqual(ingestion.pool_slots, 1)
        self.assertEqual(dbt_build.get_task("construire_et_tester_dbt").pool_slots, 2)
        self.assertEqual(backup_database.dag.get_task("backup_database").pool_slots, 2)


if __name__ == "__main__":
    unittest.main()
