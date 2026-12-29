# Ansible OptionFactory collections

This is a set of collections used by OptionFactory Ansible manifests.

## Requirements

Collections require Ansible >= 2.15.0

## Using collections

### Install a collection

To use a collection, you need to declare it in your ansible-galaxy.yml / requirements.yml declarations. 

If the collections are published on a known server (e.g. Ansible Galaxy), use its name:

```yml
collections:
  - name: optionfactory.services
    version: 5.4.0
```

The `version` is optional: when omitted, the latest release is installed. When using multiple servers, pin the source explicitly:

```yml
collections:
  - name: optionfactory.services
    source: https://galaxy.ansible.com
    version: 5.4.0
```

If the collections are not published on a known server, use its GitHub repository url:

```yml
collections:
  - name: https://github.com/optionfactory/ansible-optionfactory-collections.git#optionfactory
    type: git
    version: 5.4.0
```

Afterwards, run ansible-galaxy to install:

```bash
$ ansible-galaxy install -r ansible-galaxy.yml
```

For further clarifications please refer to the latest Ansible docs: https://docs.ansible.com/ansible/latest/user_guide/collections_using.html#install-multiple-collections-with-a-requirements-file

## Development

```bash
make deps      # create .venv with ansible-core, molecule, ansible-lint, pytest
make unit      # unit tests
make lint      # ansible-lint
make test      # unit tests + molecule scenario (targets localhost, requires root)
```

The molecule scenario runs against C(localhost) with I(become: true) and exercises real systemd units and docker containers. Ansible invokes C(sudo -n) without a terminal, and sudo's default I(timestamp_type=tty) falls back to per-process records when no tty is present, so a ticket primed in your shell is never seen. C(make test) detects this and aborts with instructions; the one-time fix is a per-user sudoers drop-in enabling global timestamp caching:

```bash
echo "Defaults:$USER timestamp_type=global" | sudo tee /etc/sudoers.d/timestamp-global
sudo chmod 440 /etc/sudoers.d/timestamp-global
```

Afterwards C(make test) prompts for the sudo password once (cache valid 15 minutes by default) and the password is never stored. C(ANSIBLE_BECOME_PASSWORD_FILE=/path/to/file make test) also works in CI since the environment is passed through.

The scenario converges docker containers and systemd units on the host (C(testapp) network and service, C(testapp-command) service, C(testapp-timer) timer) and cleans up after itself: the C(cleanup) playbook runs both before the converge (removing leftovers of previous runs) and after the verify (units, container, network and files).


### Usage

#### `optionfactory.services.bundle`
This action is a powerful tool for defining an entire service in a single operation. It manages directory creation, file and template distribution, and the configuration of the associated systemd unit.

**Example:**
```yml
- name: Provision a service bundle
  optionfactory.services.bundle:
    name: my-app
    container:
      image: "myregistry/my-app:1.0"
      network: mynet
      ip: 172.18.0.10
      env:
        TZ: Europe/Rome
      opts: "--restart unless-stopped"
      args: "--config /etc/my-app.conf"
    owner: myuser
    group: mygroup
    dirs:
      - dest: /opt/my-app/config
    files:
      - dest: /opt/my-app/config/app.conf
        content: "setting=value"
    templates:
      - src: my-app.j2
        dest: /etc/my-app.conf
```

**Main parameters:**
- `name`: (mandatory) Name of the systemd service.
- `container`, `command`: Engine blocks — exactly one is required.
  - `container`: containerized service. `engine` (`docker` (default) or `podman`), `image` (mandatory, prefetched via `community.docker.docker_image`), `opts`, `args`, `env` (a `KEY: value` mapping, rendered as `--env`), `network`, `ip` (rendered as `--network`/`--ip`), `publish` (rendered as `-p`, empty entries ignored), `mounts` (rendered as `--mount type=<type>,source=<source>,target=<target>[,readonly][,<opts>]`; each entry supports `type` (default `bind`), `source` (mandatory), `target` (defaults to `source`), `readonly` (default `true`), `opts` (comma-separated extra mount options, appended verbatim, e.g. `bind-propagation=rshared`), and `when`), `volumes` (rendered as `--volume`, empty entries ignored), `routes` (docker only: a list of `to`/`via` static routes added to the container network namespace right after it starts, for containers on several networks where only one provides the default gateway), `template` (default: `<engine>_service.j2`). Empty `opts`/`network`/`ip` values are ignored, enabling Jinja conditionals that yield empty strings.
  - `command`: runs a plain (non-container) command as a service after the network is online. `exec` (mandatory), `args`, `template` (default: `command_service.j2`).
- `dirs`, `files`, `templates`: Lists of resources to be created/distributed.
- `owner`, `group`: Default owners (default: `docker-machines`).

#### `optionfactory.services.deploy`
A callback plugin that refuses to deploy uncommitted changes and records every successful deploy as a git tag. It is enabled in the `ansible.cfg` of the project:

```ini
[defaults]
callbacks_enabled = optionfactory.services.deploy
```

and applies to the playbooks where a play defines `deploy_target` in its `vars`. The other playbooks are ignored:

```yml
- name: Deploy the application
  hosts: all
  vars:
    deploy_target: "{{ env }}"
```

`ansible-playbook` reads `ansible.cfg` from the current directory (or from `ANSIBLE_CONFIG`): when it is not read, or the callback is not enabled, the deploy runs without the check and without the tag.

`deploy_target` is `<environment>` or `<scope>/<environment>`, for a repository that deploys to several customers (`acme/production`). Each part is made of letters, digits, `-` and `_`. The environment should be the `name` of the environment in the `elaine.yaml` of the project. The value is resolved for each host, so it can use inventory variables, but not facts. An invalid value stops the run before the first task of the play.

**Before the first play** the run stops when the playbook is not in a git work tree, when files are modified, staged or untracked (and not ignored), or when git has no identity or no `origin` remote. Artifacts ignored by git are not checked: build them from the same commit.

**After a run where no host failed or was unreachable** it creates the annotated tag `deploy/<target>/<timestamp>` (e.g. `deploy/acme/production/20261229T101502Z`, UTC), one for each target, on the commit checked out when the run started. The tag is pushed to `origin`, which publishes the commit too. When the push fails, the run ends with an error and the command to retry, and the local tag is kept. The message of the tag has one `Key: value` line for each of:

| Key | Value |
| --- | --- |
| `Playbook` | path of the playbook in the repository |
| `Hosts` | the hosts of the target where tasks ran, separated by `, ` |
| `Limit` | the value of `--limit`, or `none` |
| `Tags` | the value of `--tags`, or `all` |
| `Skip-tags` | the value of `--skip-tags`, or `none` |
| `Start-at-task` | the value of `--start-at-task`, or `none` |
| `Collection` | name and version of this collection |

The hosts of an environment can be deployed separately, from different commits: the commit a host runs is the one of the latest tag that has the host in `Hosts`, not of the latest tag of the environment. With `Tags`, `Skip-tags` or `Start-at-task` set, only a part of the host was deployed.

With `--check` the callback does nothing.

#### `optionfactory.services.docker`
Automates Docker installation and configuration, including system proxies and Docker networks.
*Notes: with `package: docker-ce` (default), the official Docker repository is configured automatically (Debian and RedHat families); fact gathering is required.*

**Example:**
```yml
- name: Configure Docker
  optionfactory.services.docker:
    package: docker-ce
    users: ["remote-user"]
    proxy:
      http: "http://proxy.example.com:8080"
    network:
      name: my-bridge
      subnet: "172.20.0.0/24"
```

#### `optionfactory.services.journald`
Manages `systemd-journald` configuration.

**Example:**
```yml
- name: Configure journald
  optionfactory.services.journald:
    persistent: true
    configuration: |
      [Journal]
      SystemMaxUse=1G
```

**Parameters:**
- `persistent`: (bool) If `true` (default), creates `/var/log/journal` to make logs persistent across reboots.
- `configuration`: (string) The content to be written to `/etc/systemd/journald.conf`.

#### `optionfactory.services.ps1`
Installs a script in `/etc/profile.d/ps1.sh` that provides an advanced shell prompt. It shows:
- Dynamic true-color (24-bit) host color based on the hostname hash, cached per shell.
- Current git branch as `[branch]` (dimmed brackets, single fork, detached HEAD falls back to the short commit id).
- Visual indicator `[docker]` when the shell is inside a container (via `/.dockerenv`/`/run/.containerenv`, cgroup v2 safe).
- Status of the last command (✔/✘).

**Example:**
```yml
- name: Install custom PS1
  optionfactory.services.ps1: {}
```

#### `optionfactory.services.service`
A simplified version of `bundle` focused only on creating a systemd unit from a template.

**Example:**
```yml
- name: Provision a simple service
  optionfactory.services.service:
    name: my-simple-service
    container:
      image: "optionfactory/debian13-jdk21-keycloak2:999"
      network: mynet
      args: "start --optimized"

- name: Provision a podman service
  optionfactory.services.service:
    name: my-podman-service
    container:
      engine: podman
      image: "registry.example.com/my-app:2"

- name: Provision a command service
  optionfactory.services.service:
    name: my-agent
    command:
      exec: /usr/bin/my-agent
      args: "--config /etc/my-agent.conf"
```

**Parameters:**
- `name`: (mandatory) Name of the service.
- `container`, `command`: Engine blocks — exactly one is required (same shape as `bundle`).


#### `optionfactory.services.timer`
Provisions a oneshot systemd service and its associated timer unit in one step, then ensures the timer is started and enabled (or stopped and disabled with `enabled: false`). Supersedes the removed legopfa-specific timer.

**Example:**
```yml
- name: Renew certificates weekly inside an existing container
  optionfactory.services.timer:
    name: cert-renewal
    container:
      container: nginx-myproject
      exec: /legopfa-all
    on_boot_sec: 15min
    on_unit_active_sec: 1w

- name: Nightly backup via a plain command
  optionfactory.services.timer:
    name: backup
    command:
      exec: /usr/local/bin/backup
      args: "--all"
    on_calendar: "Mon *-*-* 05:00:00"
    persistent: true
    randomized_delay_sec: 30min
```

**Parameters:**
- `name`: (mandatory) Name of the timer and its oneshot service.
- `container`, `command`: Engine blocks — exactly one is required.
  - `container`: runs the command inside an existing, already running container via `<engine> exec`. `engine` (`docker` (default) or `podman`), `container` (mandatory, container name), `exec` (mandatory), `args`, `opts` (extra exec options, e.g. `-ti`), `template` (default: `<engine>_oneshot_service.j2`).
  - `command`: runs a plain (non-container) command. `exec` (mandatory), `args`, `template` (default: `command_oneshot_service.j2`).
- `on_boot_sec`, `on_unit_active_sec`, `on_calendar`: scheduling directives — at least one is required (empty values are ignored).
- `persistent`: (bool, default `false`) catches up on missed activations while the machine was off.
- `accuracy_sec`, `randomized_delay_sec`, `unit`: optional timer directives (`AccuracySec`, `RandomizedDelaySec`, `Unit`).
- `timer_template`: custom template for the `.timer` unit (default: `timer.j2`).
- `enabled`: (bool, default `true`) when `false` the units are still provisioned but the timer is stopped and disabled, so it never fires. A run already in progress is left to finish.


#### `optionfactory.services.wireguard_mesh`
Configures a full-mesh WireGuard VPN topology.

**Example:**
```yml
- name: Deploy WireGuard Mesh
  optionfactory.services.wireguard_mesh:
    host_ip: "10.1.1.1"
    peers:
      - host_ip: "10.1.1.1"
        wg_tunnel_cidr: "10.0.0.1/24"
        docker_mesh_subnet: "172.18.1.0/24"
        private_key: "{{ vault_node_a_priv }}"
        public_key: "PubKeyA="
      - host_ip: "10.1.1.2"
        wg_tunnel_cidr: "10.0.0.2/24"
        docker_mesh_subnet: "172.18.2.0/24"
        private_key: "{{ vault_node_b_priv }}"
        public_key: "PubKeyB="
      - host_ip: "10.1.1.3"
        wg_tunnel_cidr: "10.0.0.3/24"
        docker_mesh_subnet: "172.18.3.0/24"
        private_key: "{{ vault_node_c_priv }}"
        public_key: "PubKeyC="
```

The docker mesh network (`<interface>-docker`, default `wg-mesh-docker`) is routed, not masqueraded: it carries traffic between the nodes only. A container that also needs the internet or hosts outside the mesh must be attached to a second, masqueraded network, and **that network must have a higher gateway priority than the mesh network**, so that it provides the default gateway. With the mesh network as default gateway, traffic leaving the mesh is not masqueraded and gets no reply. The other nodes are then reached with the `routes` option of the `container` block, one route per remote `docker_mesh_subnet` via the gateway of the local one:

```yml
- name: Service on the mesh, node A
  optionfactory.services.bundle:
    name: myapp
    container:
      image: "myimage:1"
      opts: >-
        --network name=myproject,ip=172.20.0.11
        --network name=wg-mesh-docker,gw-priority=-1,ip=172.18.1.11
      routes:
        - { to: 172.18.2.0/24, via: 172.18.1.1 }
        - { to: 172.18.3.0/24, via: 172.18.1.1 }
```
