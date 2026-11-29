import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_phase_zero_files_exist():
    required = [
        "README.md", "AGENTS.md", "LESSONS.md", "CLAUDE.md", "LICENSE", "THIRD_PARTY_NOTICES.md",
        "CHANGELOG.md", "docs/SPECIFICATION.md", "docs/ARCHITECTURE.md", "docs/PROTOCOL.md",
        "docs/TEST_REPORT.md", "docs/ROADMAP.md", "pyproject.toml", "uv.lock", "groktalk.py",
        "src/groktalk/__init__.py", "src/groktalk/link/mock.py", "scripts/check_pii.sh",
        ".github/workflows/ci.yml", ".github/workflows/secrets.yml", ".gitleaks.toml",
    ]
    assert all((ROOT / path).is_file() for path in required)


def test_third_party_notices_cover_required_sources():
    notices = read("THIRD_PARTY_NOTICES.md")
    for phrase in ("yama4936/video-transceiver", "ライセンスなし", "コードの取り込みなし", "観測事実", "GrokWatch", "MIT", "Apache-2.0", "hatchling", "gitleaks", "GitHub Actions", "whisper.cpp", "macOS `say`", "tshark / Wireshark", "GPL-2.0-or-later", "pytest"):
        assert phrase in notices
    assert "https://github.com/yama4936/video-transceiver" in notices
    assert "2026-11-29" in notices


def test_protocol_has_exact_required_sections_and_no_phase_zero_confirmations():
    protocol = read("docs/PROTOCOL.md")
    for heading in ("## 確認済み", "## 先行実装の主張（未検証）", "## 未確認"):
        assert protocol.count(heading) == 1
    confirmed = protocol.split("## 確認済み", 1)[1].split("## 先行実装の主張", 1)[0]
    assert confirmed.strip() == "なし。Phase 0では実機通信を確認していません。"
    assert ".runs/" not in protocol
    assert "先行実装 https://github.com/yama4936/video-transceiver（2026-11-29 に README とコードを読んだ）" in protocol
    assert "確認方法: 文献調査" in protocol
    unconfirmed = protocol.split("## 未確認", 1)[1]
    assert all("確認日: 未" in line for line in unconfirmed.splitlines() if line.startswith("- "))


def test_test_report_marks_every_hardware_result_unverified():
    report = read("docs/TEST_REPORT.md")
    specification = read("docs/SPECIFICATION.md")
    header = next(line for line in report.splitlines() if line.startswith("| 完成条件"))
    assert all(word in header for word in ("実装済み", "テスト済み", "実機検証済み"))
    criteria = report.split("## 完成条件", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in criteria.splitlines() if line.startswith("|") and "完成条件" not in line and "---" not in line]
    assert len(rows) == 7
    assert all(line.rstrip("| ").split("|")[-1].strip() == "未" for line in rows)
    spec_rows = [line for line in specification.splitlines() if line.startswith("| ") and line.split("|", 2)[1].strip() != "条件" and "---" not in line]
    names = [line.split("|", 2)[1].strip() for line in spec_rows]
    report_names = [line.split("|", 2)[1].strip() for line in rows]
    assert report_names == names
    assert all("モックのみ" not in line for line in rows)
    assert "CI: 未実行（repo 未作成）" in report


def test_readme_and_agent_rules_include_required_safety_terms():
    readme = read("README.md")
    assert readme.splitlines()[0] == "Turn a 3COINS video transceiver into a voice interface for GrokBot on Mac mini."
    assert "実機未検証" in readme
    agents = read("AGENTS.md")
    for word in ("推測", "GrokWatch", "ネットワーク設定", "ポート公開", "外部", "force-push", "LESSONS.md", ".pii-denylist", ".runs/<step>/result.md"):
        assert word in agents


def test_readme_links_to_roadmap_for_hardware_steps_and_documents_test_commands():
    readme = read("README.md")
    assert "conversation sample.wav --mock" in readme
    assert "scripts/check_pii.sh" in readme
    assert "ROADMAP.md#実機検証の手順" in readme
    assert "## 実機検証の進め方" not in readme
    assert "mock conversation" not in readme


def test_roadmap_keeps_owner_decisions_and_hardware_acceptance_conditions():
    roadmap = read("docs/ROADMAP.md")
    for phrase in ("LANが切れる", "持ち主の承認", "N秒以内", "LOST", "PTT押下時刻", "目視記録", "TEST_REPORT.md", "GrokTalk contributors", "--redact"):
        assert phrase in roadmap


def test_notices_list_ci_tools_and_correct_wireshark_license():
    notices = read("THIRD_PARTY_NOTICES.md")
    for phrase in ("uv", "hatchling", "gitleaks", "GitHub Actions", "コミットSHA", "SHA-256", "GPL-2.0-or-later", "GrokWatch"):
        assert phrase in notices


def test_workflows_pin_actions_and_read_only_permissions():
    for path in (".github/workflows/ci.yml", ".github/workflows/secrets.yml"):
        workflow = read(path)
        assert re.search(r"(?m)^permissions:\s*\n\s+contents: read$", workflow)
        uses = re.findall(r"(?m)^\s+- uses:\s+([^\s]+)$", workflow)
        assert uses
        assert all(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}", item) for item in uses)


def test_runtime_dependencies_and_python_imports_match_phase_zero_contract():
    project = read("pyproject.toml")
    assert re.search(r"(?m)^dependencies = \[\]$", project)
    assert re.search(r"(?m)^requires-python = \">=3\.10\"$", project)
    python_sources = [path for path in (ROOT / "src").rglob("*.py")]
    contents = "\n".join(path.read_text(encoding="utf-8") for path in python_sources)
    assert "tomllib" not in contents
    assert "ExceptionGroup" not in contents


def test_grokwatch_is_not_imported_or_referenced_by_runtime_scripts():
    paths = [*(ROOT / "src").rglob("*.py"), *(ROOT / "scripts").rglob("*.sh"), *(ROOT / "deploy").rglob("*")]
    sources = [path for path in paths if path.is_file()]
    assert all("GrokWatch" not in path.read_text(encoding="utf-8") for path in sources)
    result = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True)
    tracked = [item.decode() for item in result.stdout.split(b"\0") if item]
    forbidden = (".pcap", ".pcapng", ".wav", ".aiff", ".m4a", ".env")
    assert not any(path.endswith(forbidden) for path in tracked)


def test_test_report_marks_logging_hardware_results_unverified():
    report = read("docs/TEST_REPORT.md")
    _, section = report.split("## P4-2 ログ", 1)
    section = section.split("\n## ", 1)[0]
    assert "| 項目 | 実装済み | テスト済み | 実機検証済み |" in section
    rows = [line.split("|")[1:-1] for line in section.splitlines() if line.startswith("| ")][1:]
    assert [row[0].strip() for row in rows] == [
        "本文を出さないログ", "ローテーション", "ログ先（macOS）", "CLI・パイプライン接続",
    ]
    assert all(len(row) == 4 and row[-1].strip() == "未" for row in rows)


def test_launchd_test_report_keeps_hardware_unverified():
    report = read("docs/TEST_REPORT.md")
    section = report.split("## P4-3 launchd 雛形\n", 1)[1].split("\n## ", 1)[0]
    table = [line for line in section.splitlines() if line.startswith("| ")]
    assert table[0] == "| 項目 | 実装済み | テスト済み | 実機検証済み |"
    rows = [line.split("|")[1:-1] for line in table[1:] if "---" not in line]
    assert [row[0].strip() for row in rows] == [
        "plist テンプレート", "install/uninstall/status", "launchctl 呼び出し", "ポート予約",
    ]
    assert all(row[-1].strip() == "未" for row in rows)


def test_launchd_readme_documents_approval_and_local_port():
    assert "(deploy/macos/README.md)" in read("README.md")
    deploy = read("deploy/macos/README.md")
    for phrase in ("Mac mini", "持ち主の承認", "--apply", "18731", "127.0.0.1", "実機未検証"):
        assert phrase in deploy


def test_external_command_docs_define_process_cleanup_limits():
    architecture = read("docs/ARCHITECTURE.md")
    report = read("docs/TEST_REPORT.md")
    for doc, heading in (
        (architecture, "## 外部コマンドの境界"),
        (report, "## P3-2 Bot アダプタ"),
    ):
        section = doc.split(heading, 1)[1].split("\n## ", 1)[0]
        for phrase in ("既知の制限", "別セッション", "親が先に終了", "保証する範囲", "保証しない範囲"):
            assert phrase in section
        for phrase in ("監督", "自分の", "グループ", "別グループ", "個別 PID", "使い回し", "背景プロセス"):
            assert phrase in section
        assert "waitid" not in section
