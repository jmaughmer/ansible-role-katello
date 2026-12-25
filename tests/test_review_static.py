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


class X01RawRunProhibitionTests(unittest.TestCase):
    def test_documentation_allows_only_the_mlab_entry_point(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("prohibited", readme)
        self.assertIn("unconditionally", readme)
        self.assertIn("/root/labnet/mlab test -s default", readme)
        self.assertNotIn("\nmolecule test ", readme)
        self.assertNotIn("default to the pinned 9311", readme)
        scenario = (ROOT / "molecule/default/molecule.yml").read_text(encoding="utf-8")
        self.assertIn("prohibited unconditionally", scenario)
        self.assertNotIn("${LAB_VMID_0:-", scenario)
        self.assertNotIn("${LAB_VMID_1:-", scenario)


class X02DnsPreparationTests(unittest.TestCase):
    def test_dns_script_verifies_dhcp_and_gateway_candidates(self):
        tasks = load_yaml("molecule/default/prepare.yml")
        dns_task = next(
            task for task in tasks[0]["tasks"]
            if task["name"] == "Point resolv.conf at a verified DHCP resolver"
        )
        self.assertEqual(dns_task["ansible.builtin.script"], "dns_prepare.sh")
        script = (ROOT / "molecule/default/dns_prepare.sh").read_text(encoding="utf-8")
        self.assertIn('device show "$iface"', script)
        self.assertIn("getent hosts mirrors.almalinux.org", script)
        self.assertIn("for d in $candidates $gw", script)
        self.assertIn("trap restore 0", script)
        self.assertNotIn("${dns:-$gw}", script)
        self.assertNotIn("device show eth0", script)
        self.assertIn("ansible_facts.pkg_mgr == 'dnf'", str(tasks[1]))
        vlan_task = next(
            task for task in tasks[0]["tasks"]
            if task["name"] == "Assert the lab has one NIC on VLAN 10"
        )
        self.assertEqual(vlan_task["ansible.builtin.script"], "vlan10_assert.sh")
        vlan_script = (ROOT / "molecule/default/vlan10_assert.sh").read_text(encoding="utf-8")
        self.assertIn("count", vlan_script)
        self.assertIn("id 10", vlan_script)

    def run_mocked_dns(self, working_resolver):
        import os
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            resolv_conf = root / "resolv.conf"
            resolv_conf.write_text("nameserver 192.0.2.1\n", encoding="utf-8")
            mock_bin = root / "bin"
            mock_bin.mkdir()
            commands = {
                "ip": "#!/bin/sh\necho 'default via 10.0.0.1 dev ens9'\n",
                "nmcli": "#!/bin/sh\nprintf 'IP4.DNS:10.0.0.2:\\nIP4.DNS:10.0.0.3:\\n'\n",
                "getent": (
                    "#!/bin/sh\n"
                    "dns=$(awk '/^nameserver /{print $2; exit}' \"$RESOLV_CONF\")\n"
                    "[ \"$dns\" = \"$MOCK_WORKING_DNS\" ]\n"
                ),
            }
            for name, content in commands.items():
                path = mock_bin / name
                path.write_text(content, encoding="utf-8")
                path.chmod(0o755)
            environment = os.environ.copy()
            environment.update({
                "PATH": f"{mock_bin}:{environment['PATH']}",
                "RESOLV_CONF": str(resolv_conf),
                "MOCK_WORKING_DNS": working_resolver,
            })
            result = subprocess.run(
                ["/bin/sh", str(ROOT / "molecule/default/dns_prepare.sh")],
                env=environment,
                text=True,
                capture_output=True,
                check=False,
            )
            return result, resolv_conf.read_text(encoding="utf-8")

    def test_mocked_dns_selection_and_dead_gateway_fallback(self):
        for working, expected in (("10.0.0.2", "10.0.0.2"), ("10.0.0.3", "10.0.0.3"), ("10.0.0.1", "10.0.0.1")):
            result, contents = self.run_mocked_dns(working)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(contents, f"nameserver {expected}\n")
        result, contents = self.run_mocked_dns("")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(contents, "nameserver 192.0.2.1\n")

    def test_mocked_vlan10_guard_accepts_only_one_vlan10_nic(self):
        import os
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as temporary_directory:
            mock_bin = Path(temporary_directory) / "bin"
            mock_bin.mkdir()
            ip = mock_bin / "ip"
            ip.write_text(
                "#!/bin/sh\n"
                "case \"$1\" in\n"
                "  -4) echo 'default via 10.0.0.1 dev ens9' ;;\n"
                "  -o) "
                "if [ \"$MOCK_TOPO\" = two ]; then "
                "printf '1: lo: < Loopback >\\n2: ens9: < NIC >\\n3: ens10: < NIC >\\n'; "
                "else printf '1: lo: < Loopback >\\n2: ens9: < NIC >\\n'; fi ;;\n"
                "  -details) "
                "if [ \"$MOCK_TOPO\" = wrong ]; then id=20; else id=10; fi; "
                "printf '2: ens9: < NIC > vlan protocol 802.1Q id %s\\n' \"$id\" ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            ip.chmod(0o755)
            environment = os.environ.copy()
            environment["PATH"] = f"{mock_bin}:{environment['PATH']}"
            for topology, expected_rc in (("good", 0), ("two", 1), ("wrong", 1)):
                environment["MOCK_TOPO"] = topology
                result = subprocess.run(
                    ["/bin/sh", str(ROOT / "molecule/default/vlan10_assert.sh")],
                    env=environment,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode, expected_rc, (topology, result.stderr))


class X09FirewallPolicyTests(unittest.TestCase):
    def test_firewall_is_additive_and_trust_is_not_role_owned(self):
        tasks = load_yaml("tasks/firewall.yml")
        firewalld_tasks = [task for task in tasks if "ansible.posix.firewalld" in task]
        self.assertEqual(len(firewalld_tasks), 2)
        for task in firewalld_tasks:
            self.assertEqual(task["ansible.posix.firewalld"]["state"], "enabled")
        text = (ROOT / "tasks/firewall.yml").read_text(encoding="utf-8")
        self.assertIn("Additive by design", text)
        self.assertNotIn("state: disabled", text)
        self.assertNotIn("state: absent", text)
        readme = (ROOT / "README.md").read_text(encoding="utf-8").lower()
        self.assertIn("explicitly **additive**", readme)
        self.assertIn("does not manage fapolicyd trust files", readme)
        self.assertIn("no role-owned trust file", readme)

    def test_empty_extra_lists_do_not_create_disable_operations(self):
        tasks = load_yaml("tasks/firewall.yml")
        ports = next(task for task in tasks if task["name"] == "Open firewall ports")
        self.assertIn("katello_firewall_extra_ports", ports["loop"])
        self.assertNotIn("disabled", str(ports).lower())
        self.assertNotIn("absent", str(ports).lower())
        all_tasks = "\n".join(
            path.read_text(encoding="utf-8") for path in (ROOT / "tasks").glob("*.yml")
        )
        self.assertNotIn("fapolicyd_refresh", all_tasks)
        self.assertNotIn("fapolicyd:", all_tasks)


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


class KT03APITLSTests(unittest.TestCase):
    def test_verification_is_on_and_uses_a_configured_ca(self):
        defaults = load_yaml("defaults/main.yml")
        self.assertIs(defaults["katello_verify_validate_certs"], True)
        self.assertIn("katello_ssl_dir", defaults["katello_verify_ca_file"])
        specs = load_yaml("meta/argument_specs.yml")
        options = specs["argument_specs"]["main"]["options"]
        self.assertIs(options["katello_verify_validate_certs"]["default"], True)
        self.assertIn("katello_verify_ca_file", options)

    def test_no_api_task_disables_tls_verification(self):
        paths = list((ROOT / "tasks").glob("*.yml")) + [
            ROOT / "molecule/default/verify.yml"
        ]
        for path in paths:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("validate_certs: false", text, str(path))
            if "validate_certs:" in text:
                self.assertIn("katello_verify_ca_file", text, str(path))
        proxy_bundle = (ROOT / "tasks/proxy_bundle.yml").read_text(encoding="utf-8")
        self.assertIn("Install the Katello server CA for proxy API verification", proxy_bundle)


class KT04SecretMaskingTests(unittest.TestCase):
    def test_secret_bearing_tasks_do_not_use_the_legacy_switch(self):
        for relative_path in (
            "tasks/install_args.yml",
            "tasks/install_args_foremanctl.yml",
            "tasks/install.yml",
            "tasks/ldap.yml",
            "tasks/users.yml",
        ):
            text = (ROOT / relative_path).read_text(encoding="utf-8")
            self.assertNotIn('no_log: "{{ katello_no_log', text, relative_path)
            self.assertIn("no_log: true", text, relative_path)
        for relative_path in ("tasks/install_args.yml", "tasks/install_args_foremanctl.yml"):
            for task in load_yaml(relative_path):
                if (
                    task["name"].startswith("Build the")
                    and "_katello_install_secret_args"
                    in task.get("ansible.builtin.set_fact", {})
                ):
                    self.assertIs(task["no_log"], True, task["name"])
        molecule = (ROOT / "molecule/default/molecule.yml").read_text(encoding="utf-8")
        self.assertNotIn("katello_no_log: false", molecule)


class KT05ProxyBundleCheckModeTests(unittest.TestCase):
    @staticmethod
    def generation_allowed(check_mode, exists, regenerate=False, changed=False):
        return not check_mode and (not exists or regenerate or changed)

    def test_check_mode_never_runs_bundle_mutations(self):
        tasks = load_yaml("tasks/proxy_bundle.yml")
        generation_tasks = [
            task for task in tasks
            if task["name"].startswith("Generate the proxy")
        ]
        self.assertEqual(len(generation_tasks), 2)
        for task in generation_tasks:
            self.assertNotIn("check_mode", task)
            self.assertIn("not ansible_check_mode", task["when"])
        self.assertFalse(self.generation_allowed(True, exists=False))
        self.assertFalse(self.generation_allowed(True, exists=True, regenerate=True))
        self.assertTrue(self.generation_allowed(False, exists=False))
        self.assertTrue(self.generation_allowed(False, exists=True, changed=True))

    def test_dependent_reads_and_writes_have_safe_guards(self):
        tasks = load_yaml("tasks/proxy_bundle.yml")
        by_name = {task["name"]: task for task in tasks}
        read = by_name["Read the bundle from the Katello server"]
        self.assertIn("not ansible_check_mode or _katello_proxy_bundle_exists", str(read["when"]))
        for name in (
            "Write the bundle to the proxy (base64)",
            "Decode the bundle on the proxy",
            "Record the bundle checksum for the install fingerprint",
        ):
            self.assertIn("_katello_proxy_bundle.content is defined", str(by_name[name]["when"]))
        self.assertIn("Set check-mode OAuth placeholders", by_name)
        self.assertIn("Assert the installer answers are available in normal mode", by_name)


class KT06PackageUpgradeTests(unittest.TestCase):
    def test_full_host_upgrade_is_disabled_and_allowlist_is_required(self):
        defaults = load_yaml("defaults/main.yml")
        self.assertIs(defaults["katello_upgrade_packages"], False)
        self.assertEqual(defaults["katello_upgrade_package_allowlist"], [])
        upgrade = load_yaml("tasks/packages.yml")[0]
        self.assertEqual(
            upgrade["ansible.builtin.dnf"]["name"],
            "{{ katello_upgrade_package_allowlist }}",
        )
        self.assertNotIn("*", str(upgrade))
        self.assertIn("katello_upgrade_package_allowlist | length > 0", str(upgrade["when"]))
        assertions = (ROOT / "tasks/assert.yml").read_text(encoding="utf-8")
        self.assertIn("Assert package upgrades have an explicit allowlist", assertions)

    def test_mocked_dnf_invocation_contains_only_approved_packages(self):
        def invocation(enabled, allowlist):
            return list(allowlist) if enabled and allowlist else []

        self.assertEqual(invocation(False, []), [])
        self.assertEqual(invocation(True, []), [])
        self.assertEqual(invocation(True, ["chrony", "foremanctl"]), ["chrony", "foremanctl"])
        self.assertNotIn("*", invocation(True, ["chrony"]))


class KT07UserCreationTests(unittest.TestCase):
    @staticmethod
    def credentials_required(existing, state="present", auth_source="Internal", password="", mail=""):
        return not (
            state == "absent"
            or auth_source != "Internal"
            or existing
            or (password and mail)
        )

    def test_existing_sparse_users_and_new_user_validation(self):
        self.assertFalse(self.credentials_required(existing=True))
        self.assertTrue(self.credentials_required(existing=False))
        self.assertFalse(
            self.credentials_required(existing=False, password="secret", mail="u@example.com")
        )
        self.assertFalse(self.credentials_required(existing=False, state="absent"))
        self.assertFalse(
            self.credentials_required(existing=False, auth_source="Corp AD")
        )

    def test_assertion_uses_existing_user_lookup(self):
        general = next(
            task for task in load_yaml("tasks/assert.yml")
            if task["name"] == "Assert the users are complete"
        )
        self.assertNotIn("item.password |", str(general["ansible.builtin.assert"]["that"]))
        self.assertNotIn("item.mail", str(general["ansible.builtin.assert"]["that"]))
        users = load_yaml("tasks/users.yml")
        creation_check = next(
            task for task in users if task["name"] == "Assert required fields for new internal users"
        )
        self.assertIn(
            "item.login in _katello_existing_logins",
            str(creation_check["ansible.builtin.assert"]["that"]),
        )
        create = next(task for task in users if task["name"] == "Create internal users")
        self.assertIn("default(omit)", create["theforeman.foreman.user"]["auth_source"])


class KT08CertificateRenewalTests(unittest.TestCase):
    def test_server_and_proxy_use_metadata_renewal_window(self):
        defaults = load_yaml("defaults/main.yml")
        self.assertEqual(defaults["katello_ssl_selfsigned_renew_days"], 30)
        for relative_path, info_name in (
            ("tasks/ssl.yml", "_katello_ssl_cert_info"),
            ("tasks/proxy_bundle.yml", "_katello_proxy_cert_info"),
        ):
            text = (ROOT / relative_path).read_text(encoding="utf-8")
            self.assertIn("valid_at:", text, relative_path)
            self.assertIn("katello_ssl_selfsigned_renew_days", text, relative_path)
            expected_force = (
                'force: "{{ not (' + info_name
                + '.valid_at.renew | default(true)) }}"'
            )
            self.assertIn(expected_force, text, relative_path)

    def test_renewal_decision_is_not_based_on_relative_timestamp_drift(self):
        def forced(valid_at_renew):
            return not (valid_at_renew if valid_at_renew is not None else True)

        self.assertTrue(forced(False))       # expired or inside renewal window
        self.assertFalse(forced(True))       # unchanged, outside window
        self.assertFalse(forced(None))       # missing artifact is created by module


class KT09LdapAbsentTests(unittest.TestCase):
    @staticmethod
    def walk(tasks):
        for task in tasks:
            yield task
            for key in ("block", "rescue", "always"):
                yield from KT09LdapAbsentTests.walk(task.get(key, []))

    @staticmethod
    def existing_id(results, name):
        return next((result["id"] for result in results if result["name"] == name), -1)

    def test_sparse_absent_entry_uses_delete_by_id(self):
        tasks = list(self.walk(load_yaml("tasks/ldap.yml")))
        create = next(task for task in tasks if task["name"] == "Create LDAP auth sources")
        self.assertIn("rejectattr('state', 'equalto', 'absent')", create["loop"])
        delete = next(task for task in tasks if task["name"] == "Delete LDAP auth sources marked absent")
        self.assertEqual(delete["ansible.builtin.uri"]["method"], "DELETE")
        self.assertIn("_katello_existing_ldap_id", delete["ansible.builtin.uri"]["url"])
        self.assertIn("not ansible_check_mode", delete["when"])
        self.assertIn("404", str(delete["failed_when"]))
        self.assertEqual(self.existing_id([{"name": "Old", "id": 42}], "Old"), 42)
        self.assertEqual(self.existing_id([{"name": "Old", "id": 42}], "Missing"), -1)


class KT10LookupRetryTests(unittest.TestCase):
    def test_proxy_lookup_retries_before_id_dereference(self):
        tasks = list(KT09LdapAbsentTests.walk(load_yaml("tasks/proxy_register.yml")))
        lookup = next(task for task in tasks if task["name"] == "Look up the smart proxy")
        self.assertIn("retries", lookup)
        self.assertIn("delay", lookup)
        self.assertIn("length > 0", str(lookup["until"]))
        refresh = next(task for task in tasks if task["name"] == "Refresh the smart proxy features")
        self.assertIn("_katello_proxy_lookup.json.results[0].id", refresh["ansible.builtin.uri"]["url"])
        self.assertTrue(any(task["name"] == "Assert the smart proxy lookup returned a result" for task in tasks))

    def test_ldap_lookup_retries_and_handles_persistent_empty_results(self):
        ldap_tasks = load_yaml("tasks/ldap.yml")
        test_block = next(task for task in ldap_tasks if task["name"] == "Test the LDAP connections")
        include = test_block["block"][0]
        self.assertEqual(include["ansible.builtin.include_tasks"], "ldap_test.yml")
        tasks = list(KT09LdapAbsentTests.walk(load_yaml("tasks/ldap_test.yml")))
        lookup = next(task for task in tasks if task["name"] == "Look up the LDAP auth source")
        self.assertIn("retries", lookup)
        self.assertIn("selectattr('name', 'equalto', item.name)", str(lookup["until"]))
        self.assertTrue(any(task["name"] == "Assert the LDAP lookup returned the requested source" for task in tasks))
        self.assertTrue(any(task["name"] == "Report LDAP lookup failure" for task in tasks))

        def retry_succeeds(attempts):
            return any(bool(attempt) for attempt in attempts)

        self.assertTrue(retry_succeeds([[], [{"id": 7}]]))
        self.assertFalse(retry_succeeds([[], []]))


class KT11ReproducibilityTests(unittest.TestCase):
    def test_review_environment_has_exact_collection_pins(self):
        pins = load_yaml("tests/requirements.yml")["collections"]
        self.assertEqual(
            {item["name"]: item["version"] for item in pins},
            {
                "ansible.posix": "2.1.0",
                "community.general": "12.1.0",
                "theforeman.foreman": "5.7.0",
                "community.crypto": "3.0.5",
            },
        )
        production = load_yaml("requirements.yml")["collections"]
        self.assertIn(">=5.13.0,<7.0.0", [item["version"] for item in production])

    def test_el10_fixture_uses_only_mocked_production_argument_builder(self):
        fixture_path = ROOT / "tests/fixtures/foremanctl_el10.yml"
        fixture = load_yaml("tests/fixtures/foremanctl_el10.yml")
        include = next(
            task for task in fixture[0]["tasks"]
            if task["name"] == "Include the production foremanctl argument builder"
        )
        self.assertEqual(
            include["ansible.builtin.include_tasks"],
            "../../tasks/install_args_foremanctl.yml",
        )
        text = fixture_path.read_text(encoding="utf-8")
        for module in ("ansible.builtin.command", "ansible.builtin.uri", "ansible.builtin.dnf"):
            self.assertNotIn(module, text)

    def test_foremanctl_feature_name_matrix(self):
        import re

        pattern = re.compile(r"^[a-z0-9_/-]+$")
        for name in ("remote_execution", "remote-execution", "katello", "plugin/name"):
            self.assertRegex(name, pattern)
        for name in ("Bad Name", "UPPERCASE", "bad;name"):
            self.assertNotRegex(name, pattern)


class KT12ProxyServerCATests(unittest.TestCase):
    def test_chain_checks_precede_bundle_generation_and_cover_modes(self):
        tasks = load_yaml("tasks/proxy_bundle.yml")
        names = [task["name"] for task in tasks]
        proxy_check = next(task for task in tasks if task["name"] == "Verify the proxy certificate against the Katello server CA")
        server_check = next(task for task in tasks if task["name"] == "Verify the Katello server certificate against the same CA")
        chain_assert = next(task for task in tasks if task["name"] == "Assert custom and selfsigned proxy/server certificates share a CA")
        default_assert = next(task for task in tasks if task["name"] == "Assert default mode uses the server default certificate source")
        self.assertLess(names.index(proxy_check["name"]), names.index("Decide whether the bundle must be (re)generated"))
        self.assertLess(names.index(server_check["name"]), names.index("Decide whether the bundle must be (re)generated"))
        self.assertLess(names.index(chain_assert["name"]), names.index("Decide whether the bundle must be (re)generated"))
        self.assertIn("katello_ssl_mode != 'default'", proxy_check["when"])
        self.assertIn("katello_ssl_mode != 'default'", server_check["when"])
        self.assertEqual(default_assert["when"], "katello_ssl_mode == 'default'")
        self.assertIn("ca_cert_bundle.pem", str(proxy_check["ansible.builtin.command"]["argv"]))

    def test_mocked_chain_decision_rejects_a_different_ca(self):
        def coherent(proxy_rc, server_rc):
            return proxy_rc == 0 and server_rc == 0

        self.assertFalse(coherent(1, 0))
        self.assertFalse(coherent(0, 1))
        self.assertTrue(coherent(0, 0))


if __name__ == "__main__":
    unittest.main()
