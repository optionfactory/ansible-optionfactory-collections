# Changelog

## [5.4.0]
- [NEW] Added the `optionfactory.services.deploy` callback plugin: refuses to deploy uncommitted changes and, after a successful run, pushes an annotated git tag `deploy/<target>/<timestamp>`. Enabled with `callbacks_enabled = optionfactory.services.deploy` in `ansible.cfg`, for the playbooks where a play defines `deploy_target` in its `vars`.

## [5.3.1]
- [FIX] Docker services start after `docker.service` and stop before it: the unit had `Requires=` without `After=`, so the container could start before the daemon and be stopped after it.
- [FIX] `optionfactory.services.docker`: docker is restarted only when `http-proxy.conf` changes, not on every run with a proxy configured.

## [5.3.0]
- [FIX] `optionfactory.services.wireguard_mesh`: containers on the docker mesh network reach the internet and hosts outside the mesh without a NAT rule. The masquerade added in 5.1.0 is removed: such containers attach to a second network that provides the default gateway. That network must have a higher gateway priority than the mesh network, e.g. by lowering the mesh one (`--network name=<network> --network name=wg-mesh-docker,gw-priority=-1,ip=<mesh ip>`): with the mesh network as default gateway, traffic leaving the mesh is not masqueraded and gets no reply. The containers reach the other nodes through the new `routes` option of the `container` block of `optionfactory.services.bundle` and `optionfactory.services.service` (docker engine), a list of `to`/`via` static routes added to the container network namespace right after it starts: one per remote `docker_mesh_subnet`, `via` the local mesh gateway. Traffic between mesh containers keeps the container source address.

## [5.2.0]
- [FIX] Docker services stop cleanly: the unit stopped the container with `docker rm -f`, which kills it with SIGKILL, so databases were never shut down (and backups taken after `systemctl stop` copied a killed database). `ExecStop` is now `docker stop -t 30` (SIGTERM, SIGKILL only after 30 seconds) and the container is removed in `ExecStopPost`, also when it exits on its own.

## [5.1.0]
- [NEW] Added the `enabled` option (default `true`) to `optionfactory.services.timer`: when `false` the units are still provisioned but the timer is stopped and disabled.
- [FIX] `optionfactory.services.wireguard_mesh`: containers on the docker mesh network could not reach the internet or hosts outside the mesh. Traffic leaving the mesh from `docker_mesh_subnet` is now masqueraded; traffic between mesh containers keeps the container source address.
- [FIX] Declared the `ansible.posix` collection dependency, required by `optionfactory.services.wireguard_mesh`.

## [5.0.0]
- [ENH] Rewrote the `optionfactory.services.ps1` prompt: 24-bit true color, hostname color cached per shell, git branch as `[branch]` with dimmed brackets (single fork, detached-HEAD fallback to short commit id), docker indicator via `/.dockerenv`/`/run/.containerenv` (cgroup v2 safe), ✔/✘ status icons, `\001`/`\002` readline markers. Removed Mercurial support.
- [NEW] Added `optionfactory.services.timer`: provisions a oneshot systemd service and its timer in one step. Engine blocks (`container` with `engine`/`container`/`exec`/`args`/`opts`, or `command` with `exec`/`args`), scheduling via `on_boot_sec`/`on_unit_active_sec`/`on_calendar` (at least one required), plus `persistent`, `accuracy_sec`, `randomized_delay_sec`, `unit` and custom `template`/`timer_template`.
- **[BREAKING]** [REM] Removed `optionfactory.services.legopfa`: superseded by `optionfactory.services.timer`, which produces equivalent units. Migration:
  ```yml
  # before
  - optionfactory.services.legopfa:
      container_name: my-lego-container

  # after
  - optionfactory.services.timer:
      name: legopfa-renewal
      container:
        container: my-lego-container
        exec: /legopfa-all
      on_boot_sec: 15min
      on_unit_active_sec: 1w
  ```
- **[BREAKING]** [NEW] Added engine blocks to `optionfactory.services.bundle` and `optionfactory.services.service`: exactly one of `container` or `command` is required, replacing the former flat arguments (`service_name` -> `name`; `service_image`/`service_args` -> the `image`/`opts`/`args` block options).
- [NEW] The `container` block selects the engine via `engine` (`docker` (default) or `podman`) and supports `image` (mandatory, prefetched and injected into the template context), `opts`, `args`, `env` (a `KEY: value` mapping, rendered as `--env`), `network`, `ip` (rendered as `--network`/`--ip`), `publish` (rendered as `-p`, empty entries skipped), `mounts` (rendered as `--mount type=bind,...`, each supports a `when` conditional) and `volumes` (rendered as `--volume`).
- **[BREAKING]** [ENH] The image is no longer part of the options string: it must be specified via `image`.
- **[BREAKING]** [ENH] Replaced the bundled `network_service.j2` template with `command_service.j2`: plain services use the `command` block with `exec` (mandatory) and `args`.
- [ENH] Per-engine template defaults: `docker_service.j2`, `podman_service.j2`, `command_service.j2`.
- [ENH] Updated documentation and molecule tests.
- **[BREAKING]** [ENH] `optionfactory.services.docker` now configures the official Docker repository automatically when `package` is `docker-ce`; the bundled `docker_repository` role has been removed.

## [4.1.0]
- Added the `service_image` argument used to prefetch docker images in `optionfactory.services.bundle` and `optionfactory.services.service` plugins.

## [4.0.1]
### Added
- WireGuard mesh VPN support.
