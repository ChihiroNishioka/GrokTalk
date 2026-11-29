import hashlib
import os
import plistlib
import re
import stat
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy/macos"
LABEL = "com.groktalk.agent"
SCRIPTS = ("install.sh", "uninstall.sh", "status.sh", "run-agent.sh")
SECRET = b"SENTINEL-p43-secret"


@pytest.fixture
def home(tmp_path):
    path = tmp_path / "test home"
    path.mkdir()
    return path


@pytest.fixture
def stub_bin(tmp_path):
    path = tmp_path / "bin"
    path.mkdir()
    write_stub(
        path / "launchctl",
        """printf '%s\\n' "$@" >> "$CALLS"
case "$1" in
    print)
        printf '%s\\n' 'launchctl-output-sentinel'
        exit "${PRINT_EXIT:-0}"
        ;;
    bootout) exit "${BOOTOUT_EXIT:-0}" ;;
    bootstrap) exit "${BOOTSTRAP_EXIT:-0}" ;;
esac
""",
    )
    return path


def write_stub(path, body):
    path.write_text("#!/bin/bash\nset -eu\n" + body, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def env(home, stub_bin):
    return {
        "HOME": str(home),
        "PATH": f"{stub_bin}:/usr/bin:/bin",
        "LC_ALL": "C",
        "CALLS": str(stub_bin.parent / "calls"),
    }


def run(env, script, *args, deploy=DEPLOY):
    return subprocess.run(
        ["bash", str(deploy / script), *args], env=env, capture_output=True, timeout=10
    )


def snapshot(home):
    return {
        path.relative_to(home): (
            stat.S_IFMT(path.stat().st_mode),
            stat.S_IMODE(path.stat().st_mode),
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
        )
        for path in home.rglob("*")
    }


def plist_path(home):
    return home / "Library/LaunchAgents" / f"{LABEL}.plist"


def config_path(home):
    return home / "Library/Application Support/GrokTalk/agent.env"


def test_deploy_files_and_bash_syntax():
    expected = {*SCRIPTS, f"{LABEL}.plist.in", "README.md"}
    assert {path.name for path in DEPLOY.iterdir()} == expected
    bash4 = re.compile(r"declare\s+-A|\b(?:mapfile|readarray)\b|\$\{[^}]*[,^]{2}[^}]*\}|\|&")
    private_path = "/Users" + "/"
    public_bind = ".".join(["0"] * 4)
    for name in expected:
        path = DEPLOY / name
        body = path.read_text(encoding="utf-8")
        assert "com.grokwatch" not in body.lower()
        assert public_bind not in body
        assert private_path not in body
        if name in SCRIPTS:
            assert path.stat().st_mode & 0o111 == 0o111
            assert body.startswith("#!/bin/bash\nset -eu\n")
            assert not bash4.search(body)
            assert subprocess.run(["bash", "-n", str(path)], capture_output=True).returncode == 0
    for path in [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]:
        assert private_path not in path.read_text(encoding="utf-8")


def test_install_creates_exact_plist(env, home):
    deploy = home / "repo with spaces/deploy/macos"
    deploy.mkdir(parents=True)
    for name in ("install.sh", f"{LABEL}.plist.in"):
        (deploy / name).write_bytes((DEPLOY / name).read_bytes())
    assert run(env, "install.sh", "--apply", "--no-launchctl", deploy=deploy).returncode == 0
    target = plist_path(home)
    with target.open("rb") as file:
        data = plistlib.load(file)
    logs = home / "Library/Logs/GrokTalk"
    assert data == {
        "Label": LABEL,
        "ProgramArguments": ["/bin/bash", str(deploy / "run-agent.sh")],
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "StandardOutPath": str(logs / "agent.out.log"),
        "StandardErrorPath": str(logs / "agent.err.log"),
        "EnvironmentVariables": {
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "GROKTALK_LOCAL_PORT": "18731",
            "GROKTALK_BIND_HOST": "127.0.0.1",
        },
    }
    port = int(data["EnvironmentVariables"]["GROKTALK_LOCAL_PORT"])
    assert 1024 < port < 49152
    assert port not in {8765, 8767, 8443, 11014}
    assert b"__" not in target.read_bytes()
    assert stat.S_IMODE(target.stat().st_mode) == 0o644
    assert stat.S_IMODE(logs.stat().st_mode) == 0o700
    assert not config_path(home).exists()


def test_preview_leaves_home_unchanged(env, home):
    for script, name in [("install.sh", b"com.groktalk.agent.plist"), ("uninstall.sh", b"GrokTalk")]:
        before = snapshot(home)
        for args in [(), ("--dry-run",)]:
            result = run(env, script, *args)
            assert result.returncode == 0
            assert name in result.stdout
            assert snapshot(home) == before
    assert not Path(env["CALLS"]).exists()


@pytest.mark.parametrize("logs_already_exist", [False, True])
def test_apply_is_repeatable_and_round_trip_preserves_home(env, home, logs_already_exist):
    if logs_already_exist:
        (home / "Library/Logs").mkdir(parents=True, mode=0o750)
    before = snapshot(home)
    args = ("--apply", "--no-launchctl")
    assert run(env, "install.sh", *args).returncode == 0
    installed = snapshot(home)
    original = plist_path(home).read_bytes()
    assert run(env, "install.sh", *args).returncode == 0
    assert snapshot(home) == installed
    assert plist_path(home).read_bytes() == original

    assert run(env, "uninstall.sh", *args).returncode == 0
    after = snapshot(home)
    # install が作った空の LaunchAgents/ は残ってよい。そのときだけ親の空の Library/ も残る。
    after.pop(Path("Library/LaunchAgents"), None)
    if Path("Library") not in before:
        after.pop(Path("Library"), None)
    assert after == before
    assert (home / "Library/LaunchAgents").is_dir()
    result = run(env, "uninstall.sh", *args)
    assert result.returncode == 0
    assert b"nothing to remove" in result.stdout


def test_uninstall_preserves_config_and_unrelated_plist(env, home):
    config = config_path(home)
    config.parent.mkdir(parents=True)
    config.write_bytes(b"KEY=synthetic-value\n")
    config.chmod(0o600)
    neighbor = plist_path(home).with_name("com.grokwatch.gateway.plist")
    neighbor.parent.mkdir()
    neighbor.write_bytes(b"unrelated-plist-sentinel\n")
    before = snapshot(home)
    args = ("--apply", "--no-launchctl")
    for script in ("install.sh", "status.sh", "uninstall.sh"):
        assert run(env, script, *args).returncode == 0
        assert neighbor.read_bytes() == b"unrelated-plist-sentinel\n"
    assert snapshot(home) == before
    assert run(env, "uninstall.sh", *args, "--purge").returncode == 0
    assert not config.parent.exists()
    assert neighbor.read_bytes() == b"unrelated-plist-sentinel\n"


def test_non_darwin_never_calls_launchctl(env, stub_bin):
    result = subprocess.run(["uname", "-s"], env=env, capture_output=True, check=True)
    if result.stdout != b"Linux\n":
        write_stub(stub_bin / "uname", "printf '%s\\n' Linux\n")
    for script in ("install.sh", "status.sh", "uninstall.sh"):
        result = run(env, script, "--apply")
        assert result.returncode == 0
        expected = b"unknown (not Darwin)" if script == "status.sh" else b"skipped (not Darwin)"
        assert expected in result.stdout
    assert not Path(env["CALLS"]).exists()


def test_darwin_calls_launchctl_in_order_and_hides_its_output(env, home, stub_bin):
    write_stub(stub_bin / "uname", "printf '%s\\n' Darwin\n")
    calls = Path(env["CALLS"])
    domain = f"gui/{os.getuid()}"
    service = f"{domain}/{LABEL}"
    expected = ["bootout", service, "bootstrap", domain, str(plist_path(home))]
    assert run(env, "install.sh", "--apply", "--no-launchctl").returncode == 0
    assert not calls.exists()
    assert run(env, "install.sh", "--apply", "--dry-run").returncode == 0
    assert not calls.exists()
    assert run(env, "install.sh", "--dry-run", "--apply").returncode == 0
    assert not calls.exists()
    assert run({**env, "BOOTOUT_EXIT": "1"}, "install.sh", "--apply").returncode == 0
    assert calls.read_text().splitlines() == expected
    status = run(env, "status.sh", "--apply")
    assert status.returncode == 0
    assert status.stdout.splitlines()[-1] == b"launchd: loaded"
    assert b"launchctl-output-sentinel" not in status.stdout + status.stderr
    expected += ["print", service]
    assert calls.read_text().splitlines() == expected
    assert run(env, "status.sh", "--apply", "--no-launchctl").returncode == 0
    assert calls.read_text().splitlines() == expected
    unread = run(env, "status.sh", "--no-launchctl")
    assert unread.stdout.splitlines()[-1] == b"launchd: unknown"
    status = run({**env, "PRINT_EXIT": "1"}, "status.sh", "--apply")
    assert status.stdout.splitlines()[-1] == b"launchd: not loaded"
    assert run(env, "uninstall.sh", "--apply").returncode == 0
    assert calls.read_text().splitlines() == expected + ["print", service, "bootout", service]


@pytest.mark.parametrize("script", ["install.sh", "uninstall.sh", "status.sh"])
def test_errors_do_not_disclose_environment(env, home, tmp_path, script):
    env["GROKTALK_BOT_COMMAND"] = '["x","SENTINEL-p43-secret"]'
    invalid_home = tmp_path / "invalid & synthetic"
    invalid_home.mkdir()
    no_home = {key: val for key, val in env.items() if key != "HOME"}
    cases = [
        (env, ("--bad-SENTINEL-p43-secret",)),
        ({**env, "HOME": "relative"}, ("--apply",)),
        ({**env, "HOME": str(tmp_path / "absent")}, ("--apply",)),
        ({**env, "HOME": str(invalid_home)}, ("--apply",)),
        (no_home, ("--apply",)),
    ]
    if os.geteuid() != 0:
        home.chmod(0o500)
        cases.append((env, ("--apply", "--no-launchctl")))
    try:
        for settings, args in cases:
            result = run(settings, script, *args)
            assert result.returncode in {1, 2}
            assert SECRET not in result.stdout + result.stderr
            assert os.fsencode(str(invalid_home)) not in result.stderr
    finally:
        home.chmod(0o700)

    setup = run(env, "install.sh", "--apply", "--no-launchctl")
    assert setup.returncode == 0
    result = run(env, script, "--apply", "--no-launchctl")
    assert result.returncode == 0
    assert SECRET not in setup.stdout + setup.stderr + result.stdout + result.stderr
    assert all(SECRET not in path.read_bytes() for path in home.rglob("*") if path.is_file())


def test_status_reads_without_changing_home(env, home):
    for expected in ("absent", "present"):
        before = snapshot(home)
        result = run(env, "status.sh", "--no-launchctl")
        assert result.returncode == (1 if expected == "absent" else 0)
        lines = result.stdout.decode().splitlines()
        assert len(lines) == 4
        assert lines[:3] == [f"plist: {expected}", f"logs: {expected}", "config: absent"]
        assert lines[3].startswith("launchd: ")
        assert snapshot(home) == before
        if expected == "absent":
            assert run(env, "install.sh", "--apply", "--no-launchctl").returncode == 0


def test_run_agent_checks_config_without_reading_it(env, home):
    expected = b"groktalk agent: not implemented (P4-3 scaffold)\n"
    config = config_path(home)
    result = run(env, "run-agent.sh")
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", expected)
    config.parent.mkdir(parents=True)
    config.write_bytes(b"KEY=" + SECRET + b"\n")
    config.chmod(0o644)
    result = run(env, "run-agent.sh")
    assert result.returncode == 78
    assert SECRET not in result.stdout + result.stderr
    assert len(result.stderr.splitlines()) == 1
    config.chmod(0o600)
    result = run(env, "run-agent.sh")
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", expected)


def test_install_rejects_unknown_placeholder_without_writing(env, home, tmp_path):
    deploy = tmp_path / "deploy/macos"
    deploy.mkdir(parents=True)
    (deploy / "install.sh").write_bytes((DEPLOY / "install.sh").read_bytes())
    name = f"{LABEL}.plist.in"
    (deploy / name).write_bytes((DEPLOY / name).read_bytes() + b"__UNKNOWN_SETTING__\n")
    result = run(env, "install.sh", "--apply", "--no-launchctl", deploy=deploy)
    assert result.returncode == 1
    assert snapshot(home) == {}


def test_failed_rename_keeps_plist_and_removes_temporary_file(env, home, stub_bin):
    args = ("--apply", "--no-launchctl")
    assert run(env, "install.sh", *args).returncode == 0
    before = snapshot(home)
    write_stub(stub_bin / "mv", "printf '%s\\n' \"$@\" >&2\nexit 1\n")
    result = run(env, "install.sh", *args)
    assert result.returncode == 1
    assert os.fsencode(str(home)) not in result.stdout + result.stderr
    assert snapshot(home) == before


def test_uninstall_keeps_files_when_bootout_leaves_service_loaded(env, home, stub_bin):
    write_stub(stub_bin / "uname", "printf '%s\\n' Darwin\n")
    assert run(env, "install.sh", "--apply", "--no-launchctl").returncode == 0
    before = snapshot(home)
    failed_bootout = {**env, "BOOTOUT_EXIT": "1"}
    result = run(failed_bootout, "uninstall.sh", "--apply")
    assert result.returncode == 1
    assert b"launchctl-output-sentinel" not in result.stdout + result.stderr
    assert snapshot(home) == before
    assert run({**failed_bootout, "PRINT_EXIT": "1"}, "uninstall.sh", "--apply").returncode == 0
    assert not plist_path(home).exists()
