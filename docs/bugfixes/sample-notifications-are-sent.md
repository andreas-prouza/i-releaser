# Notifications are sent to the sample address of the template

- **Status:** finished (2026-12-24; tested with `tests/test_notifications.py` and `tests/test_first_admin.py`)
- **Type:** bug (data sent to a sample address)
- **Priority:** P2
- **Found:** 2026-12-24, while writing the [setup page](../features/setup-page.md) (reproduced with a local receiver)


## Situation before

* The template [notifications.json](../../etc/examples/notifications.json) has active rules. `setup3.13.sh` copied it to `etc/`, since 4.1.0, although the notifications are optional.
* So an installation which never set up notifications sent each finished deployment and each failed stage to the sample URL of the template (`prod-00.westeurope.logic.azure.com/workflows/your-workflow/...`): project, version, workflow, stage, status, user and time, and the link to the deployment if `C_EXTERNAL_URL` is set. The address belongs to a service of Microsoft and names no real workflow. A message which was refused was tried four times and then logged as an error.
* Whoever deleted the file got it back with the next update.
* The tests did the same: each test server had a copy of the template.


## Fix

1. `setup3.13.sh` doesn't copy the template, neither in a new installation nor in an update. An existing file isn't changed or deleted.
2. A channel which still has the mail server or the URL of the template is never used, so an existing copy doesn't send anything either. Messages which wait in the outbox for such a channel fail without an attempt, and `Send test` refuses it. The other channels of the file work.
3. `Administration` → `System` and `Setup` show these channels, and the log has a warning when the file is loaded.


## Acceptance criteria

- [x] Test: neither a new installation nor an update gets `etc/notifications.json`; an existing file stays unchanged (`test_setup_does_not_copy_the_notifications`).
- [x] Test: with an unchanged copy of the template nothing is sent, also not from the outbox and not with `Send test` (`test_nothing_is_sent_to_the_addresses_of_the_template`).
- [x] Test: an adapted channel is used, although the other one still has its sample address (`test_an_adapted_channel_of_the_template_is_used`).
- [x] Test: the administration shows it (`test_new_installation_shows_its_open_points_and_later_ok`).


## Decisions

* The template keeps its rules: it's the example of the documentation, and with `"rules": []` an existing copy would still send.
* The sample addresses are in the code (`SAMPLE_ADDRESSES`), not read from the template: a copy of an older version is recognized too, if the template changes. A test checks that those of the template are in the list.
* `setup3.13.sh` doesn't delete an unchanged copy: it never changes files of the installation.
