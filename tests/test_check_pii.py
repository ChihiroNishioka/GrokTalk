import subprocess
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "check_pii.sh"


def make_repo(root: Path, files: dict[str, str]) -> Path:
    root.mkdir()
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    return root


def scan(root: Path, *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(SCRIPT), str(root)], capture_output=True, text=True, check=False, env=env)


def test_private_data_rules_report_only_path_line_and_rule(tmp_path):
    mac = ":".join(["02", "34", "56", "78", "9a", "bc"])
    private_ip = ".".join(["10", "23", "4", "7"])
    local_host = "mini" + ".local"
    hook = "https://" + "service.com" + "/webhook/" + "sample"
    email = "person" + "@service.invalid"
    phone = "090" + "-" + "1234" + "-" + "5678"
    key = "xai-" + "A" * 20
    root = make_repo(tmp_path / "positive", {
        "content.txt": "\n".join([mac, private_ip, local_host, hook, email, phone, key]),
        "captures/sample.pcap": "",
        ".env.testing": "",
    })
    result = scan(root)
    assert result.returncode == 1
    for rule in ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "F1"):
        assert f":{rule}\n" in result.stdout
    for value in (mac, private_ip, local_host, hook, email, phone, key):
        assert value not in result.stdout


def test_documentation_examples_and_zero_phone_are_allowed(tmp_path):
    doc_mac = ":".join(["00", "00", "5e", "00", "53", "01"])
    broadcast_mac = ":".join(["ff"] * 6)
    doc_ips = [".".join(parts) for parts in (["192", "0", "2", "4"], ["198", "51", "100", "7"], ["203", "0", "113", "8"])]
    webhook = "https://" + "service.example.com" + "/webhook/example"
    content = "\n".join([
        doc_mac, broadcast_mac, *doc_ips, "127.0.0.1", "0.0.0.0", "example" + ".local", webhook,
        "person" + "@example.com", "noreply" + "@anthropic.com", "090-0000-0000",
    ])
    root = make_repo(tmp_path / "negative", {"notes.txt": content, ".env.example": ""})
    result = scan(root)
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_allowlist_exempts_only_the_matching_value(tmp_path):
    doc_ip = ".".join(["192", "0", "2", "9"])
    private_ip = ".".join(["10", "8", "7", "6"])
    live_host = "device" + "-" + "sample" + ".local"
    hook_url = "https://" + "hooks" + "." + "slack" + ".com" + "/services/sample"
    content = "\n".join([
        doc_ip + " paired with " + private_ip,
        "example" + ".local paired with " + live_host,
        "http://localhost/hook/example paired with " + hook_url,
        "myexample" + ".local",
    ])
    root = make_repo(tmp_path / "allowlist-collisions", {"notes.txt": content})
    result = scan(root)
    assert result.returncode == 1
    assert "notes.txt:1:C2\n" in result.stdout
    assert "notes.txt:2:C3\n" in result.stdout
    assert "notes.txt:3:C4\n" in result.stdout
    assert "notes.txt:4:C3\n" in result.stdout
    for value in (private_ip, live_host, hook_url, "myexample" + ".local"):
        assert value not in result.stdout
    assert all(len(line.split(":")) == 3 for line in result.stdout.splitlines())


def test_ipv4_inside_version_text_is_not_reported(tmp_path):
    version = "release-v" + ".".join(["10", "8", "7", "6"])
    root = make_repo(tmp_path / "version-number", {"notes.txt": version})
    result = scan(root)
    assert result.returncode == 0
    assert result.stdout == ""


def test_scanner_reads_staged_blob_instead_of_worktree(tmp_path):
    blocked_host = "device" + "-" + "sample" + ".local"
    root = make_repo(tmp_path / "index-source", {"notes.txt": blocked_host})
    (root / "notes.txt").write_text("ordinary text", encoding="utf-8")
    result = scan(root)
    assert result.returncode == 1
    assert "notes.txt:1:C3\n" in result.stdout
    assert blocked_host not in result.stdout


def test_scanner_checks_c_rules_in_tracked_paths(tmp_path):
    host = "device" + "-" + "sample" + ".local"
    root = make_repo(tmp_path / "path-source", {f"nodes/{host}.txt": "ordinary text"})
    result = scan(root)
    assert result.returncode == 1
    assert ":1:C3\n" in result.stdout
    assert "ordinary text" not in result.stdout


def test_grep_failure_exits_two(tmp_path):
    root = make_repo(tmp_path / "grep-failure", {"notes.txt": "ordinary text"})
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    grep = fake_bin / "grep"
    grep.write_text("#!/bin/sh\nexit 2\n", encoding="utf-8")
    grep.chmod(0o755)
    import os

    env = dict(os.environ, PATH=f"{fake_bin}:{os.environ['PATH']}")
    result = scan(root, env=env)
    assert result.returncode == 2


def test_denylist_value_starting_with_dash_is_checked(tmp_path):
    term = "-" + "private-sample"
    root = make_repo(tmp_path / "leading-dash", {
        ".pii-denylist": term + "\n",
        "notes.txt": "label " + term,
    })
    result = scan(root)
    assert result.returncode == 1
    assert "notes.txt:1:D\n" in result.stdout
    assert term not in result.stdout


def test_denylist_terms_are_detected_without_echoing_them(tmp_path):
    term = "family" + "-word-" + "sample"
    root = make_repo(tmp_path / "denylist", {
        ".pii-denylist": term + "\n",
        "notes.txt": "private label " + term,
    })
    result = scan(root)
    assert result.returncode == 1
    assert ":D\n" in result.stdout
    assert term not in result.stdout


def test_denylist_does_not_match_unrelated_text(tmp_path):
    term = "family" + "-word-" + "sample"
    root = make_repo(tmp_path / "clean-denylist", {
        ".pii-denylist": term + "\n",
        "notes.txt": "ordinary text",
    })
    result = scan(root)
    assert result.returncode == 0
    assert result.stdout == ""
