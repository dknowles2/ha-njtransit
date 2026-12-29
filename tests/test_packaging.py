"""Rules that the release workflow needs.

`.github/workflows/release.yml` checks all of these again. But a release is
the worst time to find a problem: the tag already exists, the draft is
already published, and to fix it you must make a new release. These tests
fail in the pull request.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import warnings
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
WORKFLOWS_DIR = ROOT / ".github" / "workflows"
INTEGRATION = ROOT / "custom_components" / "njtransit"
MANIFEST = json.loads((INTEGRATION / "manifest.json").read_text())
HACS = json.loads((ROOT / "hacs.json").read_text())

SHA_PIN_RE = re.compile(r"@([0-9a-f]{40})$")

# The release workflow replaces this. It is not a possible version, on purpose.
# With a placeholder of "0.0.0", if someone set a real version, the check
# would do nothing and give no error.
VERSION_PLACEHOLDER = "0000.0.0"


def test_manifest_keeps_the_version_placeholder() -> None:
    """A version typed by hand would fail the release, not the build.

    The workflow does not run if the placeholder is not there, so that an old
    version typed by hand is never released. This test finds it earlier.
    """
    assert MANIFEST["version"] == VERSION_PLACEHOLDER


def test_hacs_filename_matches_what_the_workflow_builds() -> None:
    """hacs.json names the asset HACS downloads.

    If these are different, each installation fails at download, and the logs
    here show no error.
    """
    assert HACS["filename"] == "njtransit.zip"
    assert HACS["zip_release"] is True

    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    assert "njtransit.zip" in workflow


def test_domain_matches_the_directory() -> None:
    """HACS extracts by domain. If they are different, it installs into the wrong folder."""
    assert MANIFEST["domain"] == INTEGRATION.name


@pytest.mark.parametrize(
    "required",
    ["manifest.json", "__init__.py", "strings.json", "translations/en.json"],
)
def test_shipped_files_exist(required: str) -> None:
    """Files that the release archive checks for."""
    assert (INTEGRATION / required).is_file()


def test_manifest_keys_are_sorted_for_hassfest() -> None:
    """domain and name first, then alphabetical.

    hassfest requires this, and it is easy to break when you add a key. The
    first manifest was correct by chance until config_flow was added.
    """
    keys = list(MANIFEST)
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])


def test_no_external_requirements() -> None:
    """The API client is part of the integration, so setup installs nothing.

    If this gets an entry, the release notes and the README must say so.
    It would also be a reason to move `api/` to a PyPI package.
    """
    assert MANIFEST["requirements"] == []


def _stamp_step() -> dict[str, Any]:
    workflow = yaml.safe_load((WORKFLOWS_DIR / "release.yml").read_text())
    steps: list[dict[str, Any]] = workflow["jobs"]["release"]["steps"]
    for step in steps:
        if step.get("name") == "Stamp the release version into the manifest":
            return step
    raise AssertionError("Stamp step not found in release.yml")


def test_release_stamp_step_passes_tag_via_env() -> None:
    """The stamp step must give TAG through env, and must not put it in the shell text."""
    step = _stamp_step()
    assert "TAG" in step.get("env", {})
    assert "${{" not in step["run"]


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("2026.8.0", "2026.8.0"),
        ("v2026.8.0", "2026.8.0"),
        ("2026.8.0-rc1", "2026.8.0-rc1"),
        ("v2026.8.0.dev1", "2026.8.0.dev1"),
    ],
)
def test_release_stamp_step_updates_manifest_for_valid_tags(
    tmp_path: Path, tag: str, expected: str
) -> None:
    """Valid CalVer tags are written into manifest.json, and the key order stays the same."""
    manifest_dir = tmp_path / "custom_components" / "njtransit"
    manifest_dir.mkdir(parents=True)
    manifest_path = manifest_dir / "manifest.json"
    manifest_path.write_text((INTEGRATION / "manifest.json").read_text())

    step = _stamp_step()
    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", step["run"]],
        cwd=tmp_path,
        env={**os.environ, "TAG": tag},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    stamped = json.loads(manifest_path.read_text())
    assert stamped["version"] == expected
    keys = list(stamped)
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])


@pytest.mark.parametrize(
    "bad_tag",
    [
        "",
        "$(id)",
        '2026.8.0"; id #',
        "2026.8.0' + 'x",
        "2026.8.0/../../etc/passwd",
        "2026.8.0&touch pwned",
        "2026.8.0\n",
        "not-a-version",
    ],
)
def test_release_stamp_step_rejects_malicious_tags(
    tmp_path: Path, bad_tag: str
) -> None:
    """Tags with shell metacharacters or wrong syntax fail safely."""
    manifest_dir = tmp_path / "custom_components" / "njtransit"
    manifest_dir.mkdir(parents=True)
    manifest_path = manifest_dir / "manifest.json"
    original = (INTEGRATION / "manifest.json").read_text()
    manifest_path.write_text(original)

    step = _stamp_step()
    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", step["run"]],
        cwd=tmp_path,
        env={**os.environ, "TAG": bad_tag},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert manifest_path.read_text() == original
    assert not (tmp_path / "pwned").exists()


def test_release_stamp_step_rejects_missing_placeholder(tmp_path: Path) -> None:
    """The stamp step fails with an error if manifest.json does not have 0000.0.0."""
    manifest_dir = tmp_path / "custom_components" / "njtransit"
    manifest_dir.mkdir(parents=True)
    manifest_path = manifest_dir / "manifest.json"
    bad_manifest = {**MANIFEST, "version": "2026.7.0"}
    manifest_path.write_text(json.dumps(bad_manifest, indent=2) + "\n")

    step = _stamp_step()
    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", step["run"]],
        cwd=tmp_path,
        env={**os.environ, "TAG": "2026.8.0"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert json.loads(manifest_path.read_text())["version"] == "2026.7.0"


def test_workflows_have_permissions_and_sha_pinned_actions() -> None:
    """Every workflow sets top-level permissions and pins actions to 40-char SHAs."""
    for workflow_path in sorted(WORKFLOWS_DIR.glob("*.yml")):
        data = yaml.safe_load(workflow_path.read_text())
        assert "permissions" in data, (
            f"{workflow_path.name} missing top-level permissions"
        )
        for job_name, job in data.get("jobs", {}).items():
            for step in job.get("steps", []):
                uses = step.get("uses")
                if uses is not None:
                    assert SHA_PIN_RE.search(uses), (
                        f"{workflow_path.name}:{job_name} action {uses!r} is not SHA-pinned"
                    )


def test_ci_workflow_invariants() -> None:
    """release-drafter adds labels again when a PR is edited."""
    drafter = yaml.safe_load((WORKFLOWS_DIR / "release-drafter.yml").read_text())
    assert "edited" in drafter["on"]["pull_request"]["types"]


def test_deprecations_fail_the_suite() -> None:
    """A deprecation warning in a test is an error, in CI and on your computer.

    The test raises one, because the filter is in `conftest.py`. If the
    filter were removed, it would look the same as having no deprecations.
    """
    with pytest.raises(DeprecationWarning):
        warnings.warn("canary", DeprecationWarning, stacklevel=1)


def test_the_release_draft_is_numbered_by_calver() -> None:
    """The draft's version comes from `next_calver.py`, not the resolver.

    Alone, release-drafter increases one number of the last tag, so it gave
    `2026.9.4` in November. If you remove the `version` input, or the step
    that gives it a value, that problem comes back. Nothing fails, because a
    wrong number is still a number.
    """
    drafter = yaml.safe_load((WORKFLOWS_DIR / "release-drafter.yml").read_text())
    steps = drafter["jobs"]["list_changes"]["steps"]
    calver = [step for step in steps if step.get("id") == "calver"]
    assert calver, "no step computes the CalVer version"
    assert "scripts/next_calver.py" in calver[0]["run"]
    assert "|| true" not in calver[0]["run"], "a failed lookup must fail the job"

    action = [
        step
        for step in steps
        if "release-drafter/release-drafter@" in step.get("uses", "")
    ]
    assert action[0]["with"]["version"] == "${{ steps.calver.outputs.version }}"
    assert steps.index(calver[0]) < steps.index(action[0])


def test_the_release_draft_rolls_over_on_the_first() -> None:
    """A draft last written in October must not still show October in November."""
    drafter = yaml.safe_load((WORKFLOWS_DIR / "release-drafter.yml").read_text())
    crons = [entry["cron"] for entry in drafter["on"]["schedule"]]
    # A daily run includes the 1st.
    assert any(cron.split()[2] in ("*", "1") for cron in crons)
    # The job must run on that schedule, not only on pushes. Before, it ran
    # only on `push`, so the cron would have done nothing.
    assert (
        drafter["jobs"]["list_changes"]["if"] == "github.event_name != 'pull_request'"
    )


def _drafter_step(job: str, name: str) -> dict[str, Any]:
    workflow = yaml.safe_load((WORKFLOWS_DIR / "release-drafter.yml").read_text())
    steps: list[dict[str, Any]] = workflow["jobs"][job]["steps"]
    return next(step for step in steps if step.get("name") == name)


def test_claude_writes_the_notes_with_no_write_access() -> None:
    """Claude reads text from any PR author, so its job must change nothing.

    It must also use the subscription token. An API key has a separate bill.
    """
    drafter = yaml.safe_load((WORKFLOWS_DIR / "release-drafter.yml").read_text())
    assert set(drafter["jobs"]["write_notes"]["permissions"].values()) == {"read"}

    inputs = _drafter_step("write_notes", "Write the notes with Claude")["with"]
    assert inputs["claude_code_oauth_token"] == "${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}"
    assert "anthropic_api_key" not in inputs
    assert '--tools "Read,Grep,Glob"' in inputs["claude_args"]


GENERATED_NOTES = """## What's Changed

## 🐞 Bug fixes

* fix(blueprint): refresh the countdown (#146) @dknowles2

## Installation

Install through HACS.
"""

# Stands in for `gh`. It keeps the request body, so that a test can read it.
FAKE_GH = """#!/bin/bash
echo "$*" >>gh.log
if [[ "$*" == *"--jq .draft"* ]]; then echo "${IS_DRAFT}"; fi
if [[ "$*" == *"--jq [.[]"* ]]; then cat draft.json; fi
if [[ "$*" == *"--input"* ]]; then cp release.json sent.json; fi
"""


def _run_with_fake_gh(
    tmp_path: Path, step: dict[str, Any], **env: str
) -> subprocess.CompletedProcess[str]:
    fake = tmp_path / "bin" / "gh"
    fake.parent.mkdir(exist_ok=True)
    fake.write_text(FAKE_GH)
    fake.chmod(0o755)
    return subprocess.run(
        ["bash", "-c", step["run"]],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}",
            "GH_REPO": "owner/repo",
            "TAG_NAME": "2026.12.2",
            "NOTES": GENERATED_NOTES,
            "IS_DRAFT": "true",
            "GITHUB_OUTPUT": str(tmp_path / "output"),
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
    )


def _save_draft(tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    step = _drafter_step("save_draft", "Save the draft")
    defaults = {"RELEASE_ID": "1", "HAS_WRITTEN_NOTES": "false", "RESULT": ""}
    return _run_with_fake_gh(tmp_path, step, **{**defaults, **env})


def test_the_draft_gets_the_written_notes_then_the_changelog(tmp_path: Path) -> None:
    """The written notes come first, and the installation steps stay visible."""
    result = _save_draft(
        tmp_path, RESULT=json.dumps({"markdown": "The countdown is correct."})
    )
    assert result.returncode == 0, result.stderr

    sent = json.loads((tmp_path / "sent.json").read_text())
    assert sent["tag_name"] == "2026.12.2"
    assert sent["draft"] is True
    visible, _, collapsed = sent["body"].partition("<details>")
    assert visible.startswith("The countdown is correct.")
    assert "Install through HACS." in visible
    assert "(#146)" in collapsed
    assert "Install" not in collapsed
    assert "What's Changed" not in sent["body"]


def test_a_failed_rewrite_never_replaces_written_notes(tmp_path: Path) -> None:
    """With no text from Claude, only a draft with no written notes gets the list."""
    result = _save_draft(tmp_path, HAS_WRITTEN_NOTES="true")
    assert result.returncode != 0
    assert not (tmp_path / "sent.json").exists()

    result = _save_draft(tmp_path)
    assert result.returncode == 0, result.stderr
    sent = json.loads((tmp_path / "sent.json").read_text())
    assert sent["body"].strip() == GENERATED_NOTES.strip()


def test_a_release_published_during_the_run_is_not_changed(tmp_path: Path) -> None:
    """A person can publish the draft while Claude writes."""
    result = _save_draft(
        tmp_path, IS_DRAFT="false", RESULT=json.dumps({"markdown": "Late."})
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "sent.json").exists()


@pytest.mark.parametrize(
    ("event", "extra", "changed"),
    [
        ("schedule", "", "false"),
        ("schedule", "\n* feat: a new sensor (#150) @dknowles2", "true"),
        ("push", "", "true"),
    ],
)
def test_the_daily_run_keeps_a_draft_that_is_up_to_date(
    tmp_path: Path, event: str, extra: str, changed: str
) -> None:
    """The daily run must not remove a person's changes to the draft.

    The draft here is the one that the save step writes, so this also checks
    that both steps cut the list out of the notes in the same way.
    """
    saved = _save_draft(tmp_path, RESULT=json.dumps({"markdown": "Written."}))
    assert saved.returncode == 0, saved.stderr
    draft = json.loads((tmp_path / "sent.json").read_text())
    draft["body"] = draft["body"].replace("Written.", "Edited by a person.")
    (tmp_path / "draft.json").write_text(json.dumps({**draft, "id": 1}))

    result = _run_with_fake_gh(
        tmp_path,
        _drafter_step("list_changes", "Compare with the current draft"),
        GITHUB_EVENT_NAME=event,
        NOTES=GENERATED_NOTES.replace("@dknowles2", f"@dknowles2{extra}"),
    )
    assert result.returncode == 0, result.stderr
    output = (tmp_path / "output").read_text().splitlines()
    assert f"changed={changed}" in output
    assert "release_id=1" in output
    assert "has_written_notes=true" in output
