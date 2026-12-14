import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MOCK = r"""
import json,os,subprocess,sys
from pathlib import Path
home=Path(os.environ['HOME'])
name=Path(sys.argv[0]).name
args=sys.argv[1:]
with (home/'commands').open('a') as log:log.write(json.dumps([name,*args])+'\n')
def read(service):
 p=home/(service+'.json')
 return json.loads(p.read_text()) if p.exists() else {'active':False,'enabled':False}
if name=='sudo':
 if args==['-v']:sys.exit(0)
 sys.exit(subprocess.call(args))
elif name=='uv':
 target=Path(args[args.index('--project')+1])
 failure=home/'fail-update'
 if str(home/'projects') in str(target) and failure.exists() and failure.read_text() in str(target):
  failure.unlink();sys.exit(1)
 bindir=target/'.venv/bin';bindir.mkdir(parents=True,exist_ok=True)
 python=bindir/'python'
 if not python.exists():
  if (target/'src/api').is_dir():
   source=target/'src'
   python.write_text(f'#!/bin/sh\nPYTHONPATH="{source}" exec "{sys.executable}" "$@"\n')
   python.chmod(0o700)
  else:python.symlink_to(sys.executable)
 if str(home/'projects') not in str(target):
  (target/'.venv/staging-marker').touch()
elif name=='systemctl':
 if args[0]=='daemon-reload':sys.exit(0)
 service=args[-1];state=read(service)
 unit=Path(os.environ['DEPLOY_UNIT_DIR'])/(service+'.service')
 if args[0] in ['stop','disable'] and not unit.exists():sys.exit(5)
 if args[0]=='stop':state['active']=False
 elif args[0]=='start':state['active']=True
 elif args[0]=='enable':state['enabled']=True
 elif args[0]=='disable':state['enabled']=False
 elif args[0]=='is-active':sys.exit(0 if state['active'] else 3)
 elif args[0]=='is-enabled':sys.exit(0 if state['enabled'] else 1)
 (home/(service+'.json')).write_text(json.dumps(state))
elif name=='curl':
 failure=home/'fail-health'
 if failure.exists() and failure.read_text() in args[-1]:sys.exit(22)
 print(json.dumps({'status':'ok'}))
elif name=='systemd-analyze':
 text=Path(args[-1]).read_text()
 for line in text.splitlines():
  if line.startswith('ExecStart='):
   assert Path(line.split('=',1)[1].split()[0]).is_file()
  if line.startswith('WorkingDirectory='):
   assert Path(line.split('=',1)[1]).is_dir()
elif name=='sleep':sys.exit(0)
else:sys.exit(99)
"""


def environment(tmp_path, existing_web):
    home = tmp_path / "home"
    stage = tmp_path / "stage"
    unit_dir = tmp_path / "units"
    bin_dir = tmp_path / "bin"
    for directory in [home, stage / "deploy", unit_dir, bin_dir]:
        directory.mkdir(parents=True)
    (stage / "deploy/config.sh").write_text((ROOT / "deploy/config.sh").read_text())
    for component in ["api", "web"]:
        service = f"codex-devbox-{component}"
        source = stage / component
        source.mkdir()
        (source / "version").write_text("new")
        if component == "api":
            (source / "src/api").mkdir(parents=True)
            (source / "src/api/__init__.py").touch()
            (source / "src/api/main.py").write_text("def create_app(): pass\n")
        else:
            (source / "server").mkdir()
            (source / "server/server.py").write_text("def create_app(): pass\n")
        project = home / f"projects/{service}"
        executable = project / (
            ".venv/bin/python" if component == "api" else "server/.venv/bin/python"
        )
        (stage / f"deploy/{service}.service").write_text(
            f"[Service]\nWorkingDirectory={project}\nExecStart={executable} -c pass\n"
        )
        if component == "api" or existing_web:
            project = home / f"projects/{service}"
            project.mkdir(parents=True)
            (project / "version").write_text("previous")
            (project / "removed-file").write_text("old")
            (project / ".git").mkdir()
            (project / ".git/config").write_text("repository metadata")
            (project / ".env").write_text("REMOTE_SETTING=private")
            (unit_dir / f"{service}.service").write_text("previous unit")
            (home / f"{service}.json").write_text(json.dumps({"active": True, "enabled": True}))
    runtime = home / ".local/share/codex-devbox-api"
    runtime.mkdir(parents=True)
    (runtime / "history.sqlite3").write_bytes(b"private history")
    (runtime / "prompt-projects").mkdir()
    (runtime / "prompt-projects/prompt.md").write_text("private prompt")
    mock = bin_dir / "mock"
    mock.write_text(f"#!{sys.executable}\n" + MOCK)
    mock.chmod(0o700)
    for name in ["sudo", "uv", "systemctl", "curl", "systemd-analyze", "sleep"]:
        (bin_dir / name).symlink_to(mock)
    (home / ".local/bin").mkdir(parents=True)
    (home / ".local/bin/uv").symlink_to(bin_dir / "uv")
    env = {
        **os.environ,
        "HOME": str(home),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "DEPLOY_UNIT_DIR": str(unit_dir),
    }
    return home, stage, unit_dir, env


@pytest.mark.parametrize("mode", ["api", "web", "all"])
@pytest.mark.parametrize("existing_web", [False, True])
@pytest.mark.parametrize("failure", [None, "update", "health"])
def test_transactional_deploy(tmp_path, mode, existing_web, failure):
    home, stage, units, env = environment(tmp_path, existing_web)
    failing = "api" if mode == "api" else "web"
    if failure:
        (home / f"fail-{failure}").write_text(
            f"codex-devbox-{failing}"
            if failure == "update"
            else ("8000" if failing == "api" else "3000")
        )
    result = subprocess.run(
        ["bash", str(ROOT / "deploy/apply.sh"), str(stage), mode],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (result.returncode != 0) == bool(failure), result.stdout + result.stderr
    selected = ["api", "web"] if mode == "all" else [mode]
    for component in ["api", "web"]:
        service = f"codex-devbox-{component}"
        project = home / f"projects/{service}"
        existed = component == "api" or existing_web
        changed = component in selected and not failure
        if existed or changed:
            assert (project / "version").read_text() == ("new" if changed else "previous")
            assert (units / f"{service}.service").read_text() == (
                (stage / f"deploy/{service}.service").read_text() if changed else "previous unit"
            )
            if changed:
                env_dir = project / (".venv" if component == "api" else "server/.venv")
                assert not (env_dir / "staging-marker").exists()
                if component == "api":
                    assert (project / "src/api/main.py").is_file()
            if existed:
                assert (project / ".env").read_text() == "REMOTE_SETTING=private"
                assert (project / ".git/config").read_text() == "repository metadata"
            assert (project / "removed-file").exists() == (existed and not changed)
            assert json.loads((home / f"{service}.json").read_text()) == {
                "active": True,
                "enabled": True,
            }
        else:
            assert not project.exists()
            assert not (units / f"{service}.service").exists()
            if (home / f"{service}.json").exists():
                assert json.loads((home / f"{service}.json").read_text()) == {
                    "active": False,
                    "enabled": False,
                }
    commands = [json.loads(line) for line in (home / "commands").read_text().splitlines()]
    if mode != "all":
        other = "codex-devbox-web" if mode == "api" else "codex-devbox-api"
        assert not any(command[0] == "systemctl" and other in command for command in commands)
    runtime = home / ".local/share/codex-devbox-api"
    assert (runtime / "history.sqlite3").read_bytes() == b"private history"
    assert (runtime / "prompt-projects/prompt.md").read_text() == "private prompt"
    assert "REMOTE_SETTING" not in result.stdout + result.stderr
    if failure:
        assert "Previous state restored" in result.stderr
        assert "Automatic recovery incomplete" not in result.stderr


@pytest.mark.parametrize("script", ["deploy.sh", "deploy-api.sh", "deploy-web.sh"])
def test_local_deploy_help_and_invalid_host(script):
    path = ROOT / "scripts" / script
    result = subprocess.run([str(path), "--help"], capture_output=True, text=True)
    assert result.returncode == 0 and "SSH_HOST" in result.stdout
    result = subprocess.run([str(path), "bad;command"], capture_output=True, text=True)
    assert result.returncode == 2 and "Invalid SSH host" in result.stderr


def test_rollback_restores_disabled_and_inactive_services(tmp_path):
    home, stage, units, env = environment(tmp_path, existing_web=True)
    original = {"active": False, "enabled": False}
    for component in ["api", "web"]:
        (home / f"codex-devbox-{component}.json").write_text(json.dumps(original))
    (home / "fail-update").write_text("codex-devbox-web")
    result = subprocess.run(
        ["bash", str(ROOT / "deploy/apply.sh"), str(stage), "all"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    for component in ["api", "web"]:
        assert json.loads((home / f"codex-devbox-{component}.json").read_text()) == original
        assert (units / f"codex-devbox-{component}.service").read_text() == "previous unit"


def test_staging_private_env_rejected_before_changing_services(tmp_path):
    home, stage, _, env = environment(tmp_path, existing_web=True)
    (stage / "web/.env").write_text("LOCAL=must-not-transfer")
    result = subprocess.run(
        ["bash", str(ROOT / "deploy/apply.sh"), str(stage), "all"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    commands = [json.loads(line) for line in (home / "commands").read_text().splitlines()]
    assert not any(command[:2] == ["systemctl", "stop"] for command in commands)
    assert (home / "projects/codex-devbox-api/version").read_text() == "previous"


def test_prepare_only_validates_first_install_without_sudo(tmp_path):
    home, stage, _, env = environment(tmp_path, existing_web=False)
    result = subprocess.run(
        ["bash", str(ROOT / "deploy/apply.sh"), str(stage), "all", "--prepare-only"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "No services changed" in result.stdout
    commands = [json.loads(line) for line in (home / "commands").read_text().splitlines()]
    assert not any(command[0] in ["sudo", "systemctl"] for command in commands)
    assert (home / "projects/codex-devbox-api/version").read_text() == "previous"
    assert not (home / "projects/codex-devbox-web").exists()


def test_configured_paths_and_rendered_units(tmp_path):
    home, stage, units, env = environment(tmp_path, existing_web=True)
    api_dir = home / "projects/custom-api"
    web_dir = home / "projects/custom-web"
    for component, project in [("api", api_dir), ("web", web_dir)]:
        (home / f"projects/codex-devbox-{component}").rename(project)
    settings = {
        "DEPLOY_REMOTE_USER": "service",
        "DEPLOY_REMOTE_GROUP": "service",
        "DEPLOY_REMOTE_HOME": str(home),
        "DEPLOY_API_DIR": str(api_dir),
        "DEPLOY_WEB_DIR": str(web_dir),
        "DEPLOY_API_BASE_URL": "http://server.example:8000",
        "DEPLOY_CORS_ORIGINS": "http://server.example:3000",
    }
    import shlex

    (stage / "deploy/settings.sh").write_text(
        "".join(f"{key}={shlex.quote(value)}\n" for key, value in settings.items())
    )
    for component in ["api", "web"]:
        subprocess.run(
            [
                "bash",
                "-c",
                'source "$1"; source "$2"; deploy_defaults; deploy_validate; '
                'deploy_render_unit "$3" "$4"',
                "render",
                str(ROOT / "deploy/config.sh"),
                str(stage / "deploy/settings.sh"),
                str(ROOT / f"deploy/codex-devbox-{component}.service"),
                str(stage / f"deploy/codex-devbox-{component}.service"),
            ],
            env=env,
            check=True,
        )
    result = subprocess.run(
        ["bash", str(ROOT / "deploy/apply.sh"), str(stage), "all"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (api_dir / "version").read_text() == "new"
    assert (web_dir / "version").read_text() == "new"
    assert (api_dir / ".env").read_text() == "REMOTE_SETTING=private"
    text = (units / "codex-devbox-web.service").read_text()
    assert "User=service" in text
    assert "http://server.example:8000/v1" in text
    assert "@@" not in text


def test_private_deploy_config_is_ignored():
    result = subprocess.run(
        ["git", "check-ignore", "scripts/.env.deploy"], cwd=ROOT, capture_output=True
    )
    assert result.returncode == 0
    result = subprocess.run(
        ["git", "check-ignore", "scripts/.env.deploy.example"],
        cwd=ROOT,
        capture_output=True,
    )
    assert result.returncode == 1


def test_local_driver_prepares_configured_staging_without_private_file(tmp_path):
    import io
    import pty
    import shutil
    import tarfile

    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "scripts", repo / "scripts")
    shutil.copytree(ROOT / "deploy", repo / "deploy")
    for name in [".gitignore", "README.md", "AGENTS.md"]:
        (repo / name).write_text("synthetic")
    for name in ["src", "scripts", "tests"]:
        (repo / "api" / name).mkdir(parents=True)
    for name in ["pyproject.toml", "uv.lock", ".python-version", ".env.example"]:
        (repo / "api" / name).touch()
    (repo / "scripts/.env.deploy").write_text(
        "DEPLOY_SSH_HOST=example-host\nDEPLOY_REMOTE_USER=service\n"
        "DEPLOY_REMOTE_HOME=/srv/service\nDEPLOY_API_DIR=/srv/api\n"
        "DEPLOY_WEB_DIR=/srv/web\nDEPLOY_API_HEALTH_URL=http://localhost:8000/health\n"
        "PRIVATE_SENTINEL=must-not-transfer\n"
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "uv").chmod(0o700)
    ssh = bin_dir / "ssh"
    ssh.write_text(
        f"#!{sys.executable}\n"
        "import os,sys,json\nfrom pathlib import Path\n"
        "command=sys.argv[-1]\n"
        "with Path(os.environ['COMMAND_LOG']).open('a') as f: "
        "f.write(json.dumps(sys.argv[1:])+'\\n')\n"
        "if 'mktemp' in command: print('/srv/service/.cache/codex-devbox-deploy/deploy.ABC12345')\n"
        "elif 'tar -xzf' in command:\n"
        " Path(os.environ['ARCHIVE']).write_bytes(sys.stdin.buffer.read())\n"
    )
    ssh.chmod(0o700)
    master, slave = pty.openpty()
    try:
        result = subprocess.run(
            [str(repo / "scripts/deploy-api.sh"), "override-host"],
            env={
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "DEPLOY_PREPARE_ONLY": "1",
                "DEPLOY_API_HEALTH_URL": "http://localhost:9000/health",
                "COMMAND_LOG": str(tmp_path / "commands"),
                "ARCHIVE": str(tmp_path / "archive"),
            },
            stdin=slave,
            capture_output=True,
            text=True,
            timeout=30,
        )
    finally:
        os.close(master)
        os.close(slave)
    assert result.returncode == 0, result.stdout + result.stderr
    with tarfile.open(fileobj=io.BytesIO((tmp_path / "archive").read_bytes())) as archive:
        assert not any(name.endswith(".env.deploy") for name in archive.getnames())
        settings = archive.extractfile("./deploy/settings.sh").read().decode()
        assert "must-not-transfer" not in settings
        assert "9000/health" in settings
        unit = archive.extractfile("./deploy/codex-devbox-api.service").read().decode()
        assert "WorkingDirectory=/srv/api" in unit and "User=service" in unit
    commands = [json.loads(line) for line in (tmp_path / "commands").read_text().splitlines()]
    assert all("override-host" in command for command in commands)
    assert any("--prepare-only" in command[-1] for command in commands)
    assert "--prepare-only" not in result.stdout.split("Run in Terminal")[-1]
