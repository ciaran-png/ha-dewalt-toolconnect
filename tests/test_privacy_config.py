"""This repository's audit settings catch what they are there for.

tests/test_privacy_audit.py tests the shared checks of
scripts/audit_no_secrets.py. This file tests the settings in its config block
that belong to this repository: the advertisement rule, the allow-listed UUIDs
and the password file of tools/dewalt_ble_probe.py. Text that the audit rejects
is put together at run time, so this file stays clean. If a git-ignored
.local-tag.json exists, its values are compared by content only; no test
prints them.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import ha_stubs

ha_stubs.install()

from custom_components.dewalt_toolconnect import parser  # noqa: E402
from custom_components.dewalt_toolconnect.parser import (  # noqa: E402
    KNOWN_PTI_MODELS,
    SBD_COMPANY_ID,
    decode_manufacturer_payload,
)

ROOT = Path(__file__).resolve().parents[1]
AUDIT_PATH = ROOT / "scripts" / "audit_no_secrets.py"

_spec = importlib.util.spec_from_file_location("audit_no_secrets", AUDIT_PATH)
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)

# Six consecutive bytes that are in no placeholder range, and the synthetic
# tag of tests/common.py and docs/02.
OTHER = [f"{value:02x}" for value in range(0x5A, 0x60)]
SYNTHETIC = ["fe", "ee", "dd", "cc", "bb", "aa"]
TAIL = ["80", "00", "00", "a9", "00", "00", "00", "00", "01", "75", "14"]
ADVERT_LABEL = "Hardware address inside a Tool Connect advertisement -> '"
PASSWORD_FILE = ".local-tag.json"


def advert(address: list[str], kind: str = "fe", model: tuple[str, str] = ("01", "02")) -> list[str]:
    """The 20 bytes after the company ID. The address goes in last byte first."""
    return [kind, *reversed(address), *model, *TAIL]


def advert_notations(address: list[str]) -> dict[str, str]:
    """A frame that holds the address, in the ways the repository writes one."""
    frame = advert(address)
    bare = "".join(frame)
    start = "".join(frame[:7])
    return {
        "bare": 'TAG = bytes.fromhex("' + bare + '")',
        "split literals": 'TAG = bytes.fromhex("' + start + '" "0102" "80" "0000" "a9" "00000000" "01" "75" "14")',
        "end built in code": 'CHIP = bytes.fromhex("fd' + start[2:] + '" "0103" "80" + "00" * 10)',
        "upper case": "payload " + bare.upper(),
        "docs/02 layout": "- **Commissioned steady (`payload`, 20 B):** `" + " ".join(frame) + "`",
        "with the company ID": 'amfd = bytes.fromhex("fe00' + bare + '")',
        "cut short": " ".join(frame[:10]),
        "byte list": "bytes([" + ", ".join("0x" + byte for byte in frame) + "])",
        # Flags, the manufacturer data with its company ID, the 0xFACE service.
        "whole advertising packet": "020106" + "17fffe00" + bare + "0303cefa",
    }


def labels(issues: list[str]) -> str:
    return "\n".join(issues) or "(no findings)"


class TestAdvertisementRule(unittest.TestCase):
    def test_address_in_an_advert_is_reported(self) -> None:
        wanted = "2: " + ADVERT_LABEL + ":".join(OTHER) + "'"
        for name, text in advert_notations(OTHER).items():
            with self.subTest(notation=name):
                issues = audit.scan_text("first line\n" + text + "\n")
                self.assertIn(wanted, issues, labels(issues))

    def test_synthetic_tag_passes(self) -> None:
        for name, text in advert_notations(SYNTHETIC).items():
            with self.subTest(notation=name):
                self.assertEqual(audit.scan_text(text), [])

    def test_rule_reads_the_bytes_the_parser_reads(self) -> None:
        # Every model the parser knows. Its code is byte 0, the device family
        # (byte 8) and the hardware revision (byte 7).
        for pti in KNOWN_PTI_MODELS:
            with self.subTest(pti=pti):
                frame = "".join(advert(OTHER, kind=pti[:2].lower(), model=(pti[4:], pti[2:4])))
                adv = decode_manufacturer_payload(SBD_COMPANY_ID, bytes.fromhex(frame))
                assert adv is not None
                self.assertEqual(adv.pti_code, pti)
                self.assertEqual(adv.embedded_mac, ":".join(OTHER).upper())
                for text in (frame, "fe00" + frame):
                    found = audit.payload_addresses(text)
                    self.assertEqual([address for _, _, address in found], ["".join(OTHER)])


class TestAllowLists(unittest.TestCase):
    def test_allowed_uuids_are_the_parser_constants(self) -> None:
        constants = {
            value.lower() for name, value in vars(parser).items() if name.endswith("_UUID") and isinstance(value, str)
        }
        self.assertIn(parser.REV1_PAIR_SERVICE_UUID, constants)
        self.assertIn(parser.TOOL_IDENTIFY_CHAR_UUID, constants)
        for value in sorted(constants):
            with self.subTest(uuid=value):
                self.assertEqual(audit.scan_text("uuid " + value), [])
        # The one other entry is the made-up beacon UUID of tests/test_parser.py.
        made_up = "-".join(digit * count for digit, count in zip("12345", (8, 4, 4, 4, 12)))
        self.assertEqual(audit.ALLOWED_UUIDS - constants, {made_up})

    def test_a_beacon_uuid_is_reported(self) -> None:
        # A tag gets a random beacon UUID when it is commissioned.
        beacon = "-".join(["1b2c3d4e", "5f60", "4a7b", "8c9d", "".join(OTHER)])
        cases = [
            ("Device identifier (UUID)", '"beacon_uuid": "' + beacon + '"'),
            ("Device identifier (UUID)", "beacon " + beacon.upper()),
            ("Potential 16-byte hex key", "beacon " + beacon.replace("-", "")),
        ]
        for label, line in cases:
            with self.subTest(line=line[:12]):
                issues = audit.scan_text("harmless\n" + line + "\n")
                self.assertTrue(any(issue.startswith("2: " + label) for issue in issues), labels(issues))


class TestLeakIsCaught(unittest.TestCase):
    def run_audit(self, root: Path) -> tuple[int, str]:
        output, errors = io.StringIO(), io.StringIO()
        with patch.dict(os.environ), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            os.environ.pop("AUDIT_PRIVATE_VALUES", None)
            status = audit.main(["--root", str(root)])
        return status, output.getvalue() + errors.getvalue()

    def test_audit_fails_on_a_tree_with_a_real_looking_tag(self) -> None:
        # Stands in for a capture pasted into the docs and a fixture: the
        # address is made here and written nowhere else.
        address = ":".join(OTHER)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "docs").mkdir()
            (root / "tests").mkdir()
            synthetic = advert_notations(SYNTHETIC)
            (root / "docs" / "notes.md").write_text("# Frames\n\n" + synthetic["docs/02 layout"] + "\n", encoding="utf-8")
            (root / "tests" / "common.py").write_text(synthetic["bare"] + "\n", encoding="utf-8")
            status, text = self.run_audit(root)
            self.assertEqual(status, 0, text)

            notations = advert_notations(OTHER)
            leaks = {
                "docs/notes.md": "# Frames\n\n" + notations["docs/02 layout"] + "\n",
                "tests/common.py": notations["bare"] + "\n",
                "tests/test_flow.py": 'TAG_MAC = "' + address.upper() + '"\n',
            }
            for name, text in leaks.items():
                (root / name).write_text(text, encoding="utf-8")
            status, text = self.run_audit(root)
        self.assertEqual(status, 1, text)
        self.assertIn("docs/notes.md:3: " + ADVERT_LABEL + address, text)
        self.assertIn("tests/common.py:1: " + ADVERT_LABEL + address, text)
        self.assertIn("tests/test_flow.py:1: Hardware address (MAC) -> '" + address.upper(), text)


class TestPasswordFile(unittest.TestCase):
    def tracked_files(self) -> list[str]:
        try:
            out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("not a git checkout")
        return out.splitlines()

    def test_probe_password_file_is_ignored_and_skipped(self) -> None:
        # The file holds a tag's address and password. It is the only .local-
        # name the audit skips, and .gitignore keeps it out of a commit.
        probe = (ROOT / "tools" / "dewalt_ble_probe.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'DEFAULT_PASSWORD_FILE = REPO_ROOT / "([^"]+)"', probe), [PASSWORD_FILE])
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn(PASSWORD_FILE, ignore)
        self.assertEqual({name for name in audit.SKIPPED_NAMES if name.startswith(".local-")}, {PASSWORD_FILE})

    def test_any_other_local_file_fails_the_audit(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for name in sorted(audit.SKIPPED_NAMES):
                (root / name).write_text("{}\n", encoding="utf-8")
            (root / ".local-notes.json").write_text("{}\n", encoding="utf-8")
            (root / "scan.jsonl").write_text("{}\n", encoding="utf-8")
            checked, failures = audit.audit_tree(root)
        self.assertEqual(checked, 2)
        self.assertEqual(
            failures,
            [
                ".local-notes.json: local bench scratch file must live outside the repository",
                "scan.jsonl: forbidden file extension '.jsonl'",
            ],
        )

    def test_git_file_of_a_linked_worktree_is_skipped(self) -> None:
        # In a linked worktree or a submodule, .git is a file that holds a path.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
            (root / "notes.md").write_text("# Notes\n", encoding="utf-8")
            checked, failures = audit.audit_tree(root)
        self.assertEqual((checked, failures), (1, []))

    def test_nothing_the_audit_skips_is_tracked(self) -> None:
        # The audit does not open what it skips, so git must not hold any of it.
        held = [
            path
            for path in self.tracked_files()
            if Path(path).name in audit.SKIPPED_NAMES
            or Path(path).name.startswith(".local-")
            or audit.SKIPPED_DIRS.intersection(Path(path).parts)
        ]
        self.assertEqual(held, [])

    def test_password_file_values_are_nowhere_else(self) -> None:
        path = ROOT / PASSWORD_FILE
        if not path.is_file():
            self.skipTest("no local password file")
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.skipTest("the local password file cannot be read")
        if not isinstance(record, dict):
            self.skipTest("the local password file is not a tag record")
        keys = ("mac", "cb_uuid", "beacon_uuid", "password")
        values = {str(record[key]).lower() for key in keys if record.get(key)}
        # The audit reports file names and line numbers. Never the values.
        _, failures = audit.audit_tree(ROOT, values)
        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
