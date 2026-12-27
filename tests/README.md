# Static and mocked review tests

Run the non-provisioning checks from the role directory:

```sh
python3 -m unittest tests.test_review_static tests.test_content_secret_suppression
ansible-playbook -i localhost, -c local tests/assert_test.yml
ansible-playbook --syntax-check -i examples/inventory.example.yml examples/site.yml
ansible-playbook -i localhost, -c local tests/fixtures/foremanctl_el10.yml
```

The unit suite also executes `molecule/default/dns_prepare.sh` with mocked
`ip`, `nmcli`, and `getent` commands and a temporary `resolv.conf`; it never
changes live DNS or NIC configuration. The last command includes the production
`install_args_foremanctl.yml` task with mocked inputs and assertions. It does
not invoke `foremanctl`, a package manager, an API, or a VM. `assert_test.yml` runs the production
assertion file against four local negative cases and proves each failure through `block`/`rescue`.
`tests/requirements.yml` records the exact collection versions inspected in the
review environment; the supported production ranges
remain in `../requirements.yml`.

A live EL10/foremanctl scenario was not run. The mocked EL10 scenario covers
feature/alias/tuning argument construction and the secret-argument boundary;
it is not a live compatibility claim.
