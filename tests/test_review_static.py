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


class KT02ForemanctlOwnershipTests(unittest.TestCase):
    @staticmethod
    def stale_entries(kept, desired, owned):
        """Model the role's select-owned/reject-desired policy."""
        return [entry for entry in kept if entry in owned and entry not in desired]

    def test_only_explicitly_owned_stale_entries_are_selected(self):
        kept = ["old-owned", "administrator-entry"]
        self.assertEqual(
            self.stale_entries(kept, desired=[], owned=["old-owned"]),
            ["old-owned"],
        )
        self.assertEqual(self.stale_entries(kept, desired=[], owned=[]), [])
        self.assertEqual(
            self.stale_entries(kept, desired=["old-owned"], owned=["old-owned"]),
            [],
        )

    def test_role_uses_ownership_lists_and_defaults_to_no_removal(self):
        defaults = load_yaml("defaults/main.yml")
        self.assertEqual(defaults["katello_foremanctl_owned_features"], [])
        self.assertEqual(defaults["katello_foremanctl_owned_server_aliases"], [])
        tasks = (ROOT / "tasks/install_args.yml").read_text(encoding="utf-8")
        self.assertIn("select('in', _katello_foremanctl_owned_features)", tasks)
        self.assertIn("select('in', katello_foremanctl_owned_server_aliases)", tasks)
        self.assertIn("reject('in', _katello_foremanctl_stale_aliases)", tasks)


if __name__ == "__main__":
    unittest.main()
