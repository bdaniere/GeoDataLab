import re
import unittest
from pathlib import Path

import yaml


class ForeignKeyLockOrderTests(unittest.TestCase):
    def test_intermediate_foreign_keys_follow_table_order(self):
        model_dir = Path(__file__).resolve().parents[1] / "models" / "intermediate"
        models = []
        for path in model_dir.rglob("*.yml"):
            models.extend(yaml.safe_load(path.read_text(encoding="utf-8"))["models"])

        aliases = {
            model["name"]: model.get("config", {}).get("alias", model["name"])
            for model in models
        }
        for model in models:
            targets = []
            for constraint in model.get("constraints", []):
                if constraint["type"] != "foreign_key":
                    continue
                reference = constraint["to"]
                match = re.fullmatch(r"ref\(['\"]([^'\"]+)['\"]\)", reference)
                self.assertIsNotNone(match, f"{model['name']}: {reference}")
                targets.append(aliases[match.group(1)])

            with self.subTest(model=model["name"]):
                self.assertEqual(targets, sorted(targets))


if __name__ == "__main__":
    unittest.main()
