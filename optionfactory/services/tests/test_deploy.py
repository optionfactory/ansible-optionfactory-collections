import os
import re
import subprocess
import sys

import pytest

from conftest import LINK_ROOT

INVENTORY = """
[testing]
web-testing ansible_connection=local
[production]
web-production ansible_connection=local
db-production ansible_connection=local
[testing:vars]
env=testing
[production:vars]
env=production
"""

PLAYBOOK = """
- hosts: all
  gather_facts: false
  vars:
    deploy_target: "acme/{{ env }}"
  tasks:
    - ansible.builtin.debug:
        msg: DEPLOYING
      changed_when: true
      notify: Restart
      tags: app
  handlers:
    - name: Restart
      ansible.builtin.fail:
      when: inventory_hostname == broken | default('')
"""


class Project:
    def __init__(self, root):
        self.root = root / "project"
        self.origin = root / "origin.git"
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith(("ANSIBLE_", "GIT_"))},
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "ANSIBLE_COLLECTIONS_PATH": LINK_ROOT,
            "ANSIBLE_LOCAL_TEMP": str(root / "tmp"),
        }
        (self.root / "ansible").mkdir(parents=True)
        self.write("ansible/ansible.cfg", "[defaults]\ncallbacks_enabled = optionfactory.services.deploy\n")
        self.write("ansible/hosts", INVENTORY)
        self.write("ansible/site.yml", PLAYBOOK)
        self.git("init", "--quiet", "--bare", str(self.origin))
        self.git("init", "--quiet")
        self.git("config", "user.name", "Alice")
        self.git("config", "user.email", "alice@example.com")
        self.git("remote", "add", "origin", str(self.origin))
        self.commit()

    def write(self, path, content):
        (self.root / path).write_text(content)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "--quiet", "--message", "change")

    def deploy(self, *args):
        result = subprocess.run(
            [sys.executable, "-m", "ansible", "playbook", "-i", "hosts", "site.yml", *args],
            cwd=self.root / "ansible", env=self.env, capture_output=True, text=True,
        )
        return result.returncode, result.stdout + result.stderr

    def pushed_tags(self):
        return self.git("ls-remote", "--tags", "--refs", "origin").splitlines()

    def message(self, tag):
        return self.git("tag", "--list", "--format=%(contents)", tag).splitlines()


@pytest.fixture
def project(tmp_path):
    return Project(tmp_path)


def test_each_target_is_tagged_and_pushed_once(project):
    # one host per batch: the tags do not depend on how the play is split
    project.write("ansible/site.yml", PLAYBOOK.replace("gather_facts: false", "gather_facts: false\n  serial: 1"))
    project.commit()

    code, output = project.deploy()

    assert code == 0, output
    production, testing = [line.split("refs/tags/")[1] for line in project.pushed_tags()]
    assert re.fullmatch(r"deploy/acme/production/\d{8}T\d{6}Z", production)
    assert re.fullmatch(r"deploy/acme/testing/\d{8}T\d{6}Z", testing)
    assert project.git("rev-parse", production + "^{commit}") == project.git("rev-parse", "HEAD")
    message = project.message(production)
    assert message[:-1] == [
        "Playbook: ansible/site.yml",
        "Hosts: db-production, web-production",
        "Limit: none",
        "Tags: all",
        "Skip-tags: none",
        "Start-at-task: none",
    ]
    assert re.fullmatch(r"Collection: optionfactory\.services \d+\.\d+\.\d+\S*", message[-1])


def test_a_partial_deploy_is_told_by_the_message(project):
    code, output = project.deploy("--limit", "db-production", "--tags", "app")

    assert code == 0, output
    [tag] = [line.split("refs/tags/")[1] for line in project.pushed_tags()]
    assert {"Hosts: db-production", "Limit: db-production", "Tags: app"} <= set(project.message(tag))


@pytest.mark.parametrize("path", ["ansible/hosts", "untracked.txt"])
def test_uncommitted_changes_stop_the_run_before_any_task(project, path):
    project.write(path, INVENTORY + "\n# changed\n")

    code, output = project.deploy()

    assert code == 1
    assert path in output
    assert "DEPLOYING" not in output


def test_an_invalid_target_stops_the_run_before_any_task(project):
    code, output = project.deploy("-e", "env=pre.production")

    assert code == 1
    assert "invalid deploy_target 'acme/pre.production'" in output
    assert "DEPLOYING" not in output


@pytest.mark.parametrize("args, reason", [
    (["-e", "broken=web-production"], "failed or unreachable hosts: web-production"),
    (["--tags", "nothing"], "no task ran on the hosts to deploy"),
])
def test_no_tag_when_a_handler_fails_or_no_task_runs(project, args, reason):
    _, output = project.deploy(*args)

    assert reason in " ".join(output.split())
    assert project.git("tag") == ""


def test_check_mode_neither_refuses_nor_tags(project):
    project.write("untracked.txt", "")

    code, output = project.deploy("--check")

    assert code == 0, output
    assert project.git("tag") == ""


def test_a_playbook_without_target_is_ignored(project):
    project.write("ansible/site.yml", PLAYBOOK.replace("deploy_target", "other"))

    code, output = project.deploy()

    assert code == 0, output
    assert project.git("tag") == ""


def test_a_failed_push_fails_the_run_and_keeps_the_tag(project):
    project.origin.rename(project.origin.with_name("moved.git"))

    code, output = project.deploy("--limit", "testing")

    assert code == 1
    tag = project.git("tag")
    assert f"git push origin refs/tags/{tag}" in output
