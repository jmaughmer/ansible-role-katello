"""KT-04 execution-backed checks for Katello content credentials.

The replays execute the role's real ``tasks/content.yml`` through
``ansible-playbook --check -vvv``.  A temporary collection provides fake
Foreman modules which return their invocation and can be made to fail with a
canary.  No Foreman API, Molecule scenario, package operation, or service is
contacted.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
CANARY = "kt-private-key-canary"


def walk_tasks(value):
    if isinstance(value, list):
        for item in value:
            yield from walk_tasks(item)
    elif isinstance(value, dict):
        if "name" in value and not any(
            section in value for section in ("block", "rescue", "always")
        ):
            yield value
        for section in ("block", "rescue", "always"):
            yield from walk_tasks(value.get(section, []))


FAKE_MODULE = '''\
import json
import os

from ansible.module_utils.basic import AnsibleModule


MODULE_NAME = "{module_name}"
ARGUMENTS = (
    "server_url", "username", "password", "validate_certs", "ca_path",
    "name", "organization", "content_type", "content", "state", "product",
    "repository", "label", "description", "gpg_key", "ssl_ca_cert",
    "ssl_client_cert", "ssl_client_key", "sync_plan", "url",
    "download_policy", "mirroring_policy", "verify_ssl_on_sync",
    "upstream_username", "upstream_password", "http_proxy_policy",
    "http_proxy", "unprotected", "os_versions", "arch", "checksum_type",
    "retain_package_versions_count", "ignorable_content",
    "docker_upstream_name", "include_tags", "exclude_tags", "deb_releases",
    "deb_components", "deb_architectures",
)


def main():
    module = AnsibleModule(
        argument_spec={name: {"type": "raw"} for name in ARGUMENTS},
        supports_check_mode=True,
    )
    log_path = os.environ.get("KT_REPLAY_LOG")
    if log_path:
        with open(log_path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps({
                "module": MODULE_NAME,
                "has_canary": module.params.get("ssl_client_key") == "kt-private-key-canary",
            }) + "\\n")
    if os.environ.get("KT_REPLAY_FAIL") == MODULE_NAME:
        module.fail_json(
            msg="fixture failure",
            stderr="kt-private-key-canary",
            invocation={"module_args": module.params},
        )
    # Return the invocation deliberately: without task-level no_log this makes
    # the verbose replay expose ssl_client_key just as the Foreman modules do.
    module.exit_json(changed=False, invocation={"module_args": module.params})


if __name__ == "__main__":
    main()
'''


def make_fake_collection(root):
    collection = root / "ansible_collections/theforeman/foreman"
    modules = collection / "plugins/modules"
    modules.mkdir(parents=True)
    (collection / "meta").mkdir()
    (collection / "meta/runtime.yml").write_text(
        """action_groups:
  foreman:
    - content_credential
    - product
    - repository
    - repository_sync
""",
        encoding="utf-8",
    )
    (collection / "MANIFEST.json").write_text(
        json.dumps({
            "collection_info": {
                "namespace": "theforeman",
                "name": "foreman",
                "version": "0.0.0",
            }
        }),
        encoding="utf-8",
    )
    for name in (
        "content_credential", "product", "repository", "repository_sync", "foreman",
    ):
        path = modules / (name + ".py")
        path.write_text(FAKE_MODULE.replace("{module_name}", name), encoding="utf-8")
        path.chmod(0o755)


def replay_play(task, no_log=None):
    product = {"name": "Fixture product"}
    repository = {"name": "Fixture repository", "url": "https://example.invalid/repo"}
    if task in ("product", "both"):
        product["ssl_client_key"] = CANARY
    if task in ("repository", "both"):
        repository["ssl_client_key"] = CANARY
    product["repositories"] = [repository]
    variables = {
        "katello_hostname": "127.0.0.1",
        "katello_admin_username": "fixture-admin",
        "katello_admin_password": "fixture-admin-password",
        "katello_verify_validate_certs": False,
        "katello_initial_organization": "Fixture organization",
        "katello_content_credentials": [],
        "katello_products": [product],
        "katello_sync_repositories": False,
    }
    if no_log is not None:
        variables["katello_no_log"] = no_log
    return {
        "name": "KT-04 real content task replay",
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "vars": variables,
        "tasks": [{
            "name": "Include the real Katello content tasks",
            "ansible.builtin.include_tasks": str(ROOT / "tasks/content.yml"),
        }],
    }


class KT04ContentSecretSuppressionTests(unittest.TestCase):
    def test_every_content_task_has_unconditional_no_log(self):
        tasks = list(walk_tasks(yaml.safe_load(
            (ROOT / "tasks/content.yml").read_text(encoding="utf-8")
        )))
        self.assertEqual(
            {task["name"] for task in tasks},
            {
                "Select the products that are not being removed",
                "Create content credentials",
                "Create products",
                "Create repositories",
                "Sync repositories",
            },
        )
        for task in tasks:
            with self.subTest(task=task["name"]):
                self.assertIs(task.get("no_log"), True)

    def run_replay(self, task, no_log=None, fail=False):
        with tempfile.TemporaryDirectory(prefix="katello-kt04-") as directory:
            root = Path(directory)
            make_fake_collection(root)
            for temporary in ("local-tmp", "remote-tmp"):
                (root / temporary).mkdir()
            config = root / "ansible.cfg"
            config.write_text(
                f"""[defaults]
interpreter_python = /usr/bin/python3
local_tmp = {root / 'local-tmp'}
remote_tmp = {root / 'remote-tmp'}
forks = 1
""",
                encoding="utf-8",
            )
            playbook = root / "playbook.yml"
            playbook.write_text(
                yaml.safe_dump([replay_play(task, no_log=no_log)], sort_keys=False),
                encoding="utf-8",
            )
            log = root / "invocations.jsonl"
            environment = os.environ.copy()
            environment.update({
                "ANSIBLE_COLLECTIONS_PATH": str(root),
                "ANSIBLE_COLLECTIONS_PATHS": str(root),
                "ANSIBLE_CONFIG": str(config),
                "ANSIBLE_NOCOLOR": "1",
                "ANSIBLE_RETRY_FILES_ENABLED": "0",
                "ANSIBLE_LOCALHOST_WARNING": "False",
                "ANSIBLE_INVENTORY_UNPARSED_WARNING": "False",
                "KT_REPLAY_LOG": str(log),
            })
            environment.pop("ANSIBLE_NO_LOG", None)
            if fail:
                environment["KT_REPLAY_FAIL"] = task
            else:
                environment.pop("KT_REPLAY_FAIL", None)
            result = subprocess.run(
                [
                    "ansible-playbook", "--check", "-vvv",
                    "-i", "localhost,", "-c", "local", str(playbook),
                ],
                cwd=root,
                env=environment,
                text=True,
                capture_output=True,
                check=False,
                timeout=180,
            )
            invocations = []
            if log.exists():
                invocations = [
                    json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()
                ]
            return result, invocations

    def assert_canary_absent(self, result):
        for stream in (result.stdout, result.stderr, result.stdout + result.stderr):
            self.assertEqual(stream.count(CANARY), 0, stream)

    def assert_successful_replay(self, result, invocations, task):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_canary_absent(result)
        expected_module = "product" if task == "product" else "repository"
        if task == "both":
            expected_modules = {"product", "repository"}
        else:
            expected_modules = {expected_module}
        self.assertTrue(expected_modules.issubset(
            {entry["module"] for entry in invocations}
        ), invocations)
        if task == "both":
            self.assertTrue(all(
                entry["has_canary"]
                for entry in invocations if entry["module"] in expected_modules
            ), invocations)
        else:
            self.assertTrue(any(
                entry["module"] == expected_module and entry["has_canary"]
                for entry in invocations
            ), invocations)

    @unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is not installed")
    def test_product_check_mode_verbose_replay_masks_private_key(self):
        result, invocations = self.run_replay("product", no_log=False)
        self.assert_successful_replay(result, invocations, "product")

    @unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is not installed")
    def test_repository_check_mode_verbose_replay_masks_private_key(self):
        result, invocations = self.run_replay("repository", no_log=False)
        self.assert_successful_replay(result, invocations, "repository")

    @unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is not installed")
    def test_default_check_mode_verbose_replay_masks_private_keys(self):
        result, invocations = self.run_replay("both")
        self.assert_successful_replay(result, invocations, "both")

    @unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is not installed")
    def test_product_error_control_masks_private_key(self):
        result, invocations = self.run_replay("product", no_log=False, fail=True)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_canary_absent(result)
        self.assertTrue(any(
            entry["module"] == "product" and entry["has_canary"]
            for entry in invocations
        ), invocations)

    @unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is not installed")
    def test_repository_error_control_masks_private_key(self):
        result, invocations = self.run_replay("repository", no_log=False, fail=True)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_canary_absent(result)
        self.assertTrue(any(
            entry["module"] == "repository" and entry["has_canary"]
            for entry in invocations
        ), invocations)


if __name__ == "__main__":
    unittest.main()
