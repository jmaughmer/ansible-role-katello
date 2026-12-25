"""Static, non-provisioning checks for the review remediations."""

from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


def load_yaml(relative_path):
    with (ROOT / relative_path).open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


class KT01MoleculeSafetyTests(unittest.TestCase):
    def test_vmids_are_required_and_destroy_is_not_in_the_sequence(self):
        scenario = load_yaml("molecule/default/molecule.yml")
        platforms = scenario["platforms"]
        self.assertEqual(
            [platform["newid"] for platform in platforms],
            ["${LAB_VMID_0}", "${LAB_VMID_1}"],
        )
        self.assertNotIn("destroy", scenario["scenario"]["test_sequence"])
        self.assertNotIn("9311", str(platforms))
        self.assertNotIn("9312", str(platforms))


if __name__ == "__main__":
    unittest.main()
