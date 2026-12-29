DOCUMENTATION = r'''
name: deploy
type: notification
short_description: refuse to deploy uncommitted changes and tag every successful deploy in git
description:
    - Applies to the playbooks where at least one play defines C(deploy_target) in its C(vars). Other playbooks are ignored.
    - Before the first play, stops the run when the playbook is not in a git work tree, when files are modified,
      staged or untracked (and not ignored), or when git has no identity or no C(origin) remote to record the deploy with.
    - After a run where no host failed or was unreachable, creates the annotated tag
      C(deploy/<target>/<timestamp>) on the commit that was checked out at the start, and pushes it to C(origin).
    - C(deploy_target) is C(<environment>) or C(<scope>/<environment>), each made of letters, digits, C(-) and C(_).
      It is resolved for each host, so it can use inventory variables. A run that deploys several targets creates one tag for each.
    - When the push fails the local tag is kept, and the run ends with an error and the command to retry.
    - Does nothing with C(--check).
requirements:
    - git on the controller
    - C(callbacks_enabled = optionfactory.services.deploy) in the C([defaults]) section of C(ansible.cfg)
'''

import datetime
import functools
import json
import os
import re
import subprocess
import sys

import yaml

from ansible import context
from ansible.errors import AnsibleError
from ansible.plugins.callback import CallbackBase
from ansible.template import Templar

TARGET = re.compile(r'[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)?')
COLLECTION_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir)


def stops_the_run_on_error(method):
    """
    Ansible turns the exceptions raised by a callback into warnings and goes
    on with the playbook: SystemExit is the only one that stops it.
    """
    @functools.wraps(method)
    def wrapper(self, *args):
        try:
            method(self, *args)
        except Exception as e:
            self._display.error(f"deploy: {e}", wrap_text=False)
            sys.exit(1)
    return wrapper


def collection_version():
    # MANIFEST.json is only in installed collections, galaxy.yml only in the sources
    manifest = os.path.join(COLLECTION_ROOT, 'MANIFEST.json')
    if os.path.exists(manifest):
        with open(manifest) as f:
            return json.load(f)['collection_info']['version']
    with open(os.path.join(COLLECTION_ROOT, 'galaxy.yml')) as f:
        return yaml.safe_load(f)['version']


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = 'notification'
    CALLBACK_NAME = 'optionfactory.services.deploy'
    CALLBACK_NEEDS_ENABLED = True

    def _git(self, *args, stdin=None):
        result = subprocess.run(['git', '-C', self._directory, *args], input=stdin, capture_output=True, text=True)
        if result.returncode != 0:
            raise AnsibleError(f"git {args[0]} failed: {result.stderr.strip()}")
        return result.stdout.rstrip('\n')

    @stops_the_run_on_error
    def v2_playbook_on_start(self, playbook):
        self._hosts_by_target = {}
        self._recording = not context.CLIARGS.get('check') and any('deploy_target' in play.vars for play in playbook.get_plays())
        if not self._recording:
            return
        path = os.path.realpath(playbook._file_name)
        self._directory = os.path.dirname(path)
        self._playbook = os.path.relpath(path, os.path.realpath(self._git('rev-parse', '--show-toplevel')))
        uncommitted = self._git('status', '--porcelain', '--untracked-files=normal')
        if uncommitted:
            raise AnsibleError(f"refusing to deploy uncommitted changes:\n{uncommitted}")
        self._commit = self._git('rev-parse', '--verify', 'HEAD')
        self._git('var', 'GIT_COMMITTER_IDENT')
        self._git('remote', 'get-url', 'origin')
        self._collection = f"optionfactory.services {collection_version()}"

    @stops_the_run_on_error
    def v2_playbook_on_play_start(self, play):
        if not self._recording or 'deploy_target' not in play.vars:
            return
        variable_manager = play.get_variable_manager()
        # with 'serial' this runs once per batch: ignoring the restriction to the batch, every target is validated before the first one
        for host in variable_manager._inventory.get_hosts(play.hosts, ignore_restrictions=True):
            variables = variable_manager.get_vars(play=play, host=host)
            target = str(Templar(loader=play.get_loader(), variables=variables).template(variables['deploy_target']))
            if not TARGET.fullmatch(target):
                raise AnsibleError(f"invalid deploy_target '{target}' for {host.name}: expected <environment> or <scope>/<environment>, "
                                   "made of letters, digits, '-' and '_'")
            self._hosts_by_target.setdefault(target, set()).add(host.name)

    @stops_the_run_on_error
    def v2_playbook_on_stats(self, stats):
        if not self._recording:
            return
        failed = sorted(host for host in stats.processed if stats.failures.get(host) or stats.dark.get(host))
        if failed:
            self._display.warning(f"deploy: no tag created, failed or unreachable hosts: {', '.join(failed)}")
            return
        timestamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        tags = []
        for target, targeted in sorted(self._hosts_by_target.items()):
            # hosts where no task ran, e.g. because of --tags, were not deployed
            hosts = sorted(targeted.intersection(stats.processed))
            if hosts:
                tag = f"deploy/{target}/{timestamp}"
                self._git('tag', '--annotate', '--file=-', tag, self._commit, stdin=self._message(hosts))
                tags.append(tag)
        if not tags:
            self._display.warning("deploy: no tag created, no task ran on the hosts to deploy")
            return
        refs = [f"refs/tags/{tag}" for tag in tags]
        try:
            self._git('push', 'origin', *refs)
        except AnsibleError as e:
            raise AnsibleError(f"the deploy succeeded but its tag is only local, {e}\n"
                               f"retry with: git push origin {' '.join(refs)}") from e
        for tag in tags:
            self._display.display(f"deploy: tagged {self._commit[:8]} as {tag}", color='bright purple')

    def _message(self, hosts):
        return '\n'.join([
            f"Playbook: {self._playbook}",
            f"Hosts: {', '.join(hosts)}",
            f"Limit: {context.CLIARGS.get('subset') or 'none'}",
            f"Tags: {', '.join(context.CLIARGS.get('tags') or ['all'])}",
            f"Skip-tags: {', '.join(context.CLIARGS.get('skip_tags') or ['none'])}",
            f"Start-at-task: {context.CLIARGS.get('start_at_task') or 'none'}",
            f"Collection: {self._collection}",
        ])
