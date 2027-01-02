"""Check service guest selection, staging and commands without entering a namespace."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from evidence.server_build import edge, reader

SCRIPT = Path(__file__).with_name("guest.sh").read_text()


def section(start, end):
    first = SCRIPT.index(start)
    return SCRIPT[first:SCRIPT.index(end, first)]


# Select only argument handling. The real setup, installation, service
# management and cleanup commands are never passed to bash.
STAGE, VALIDATE = section('python3 -B - "$archive"', "\nPY\n").split(" <<'PY'\n")
STUB = r"""
stage=stage
enter=(capture isolated)
sha256sum() { :; }
cut() { :; }
python3() { capture python3 "$@"; }
capture() { printf '%s\t' "$@" >&3; printf '\n' >&3; }
exec 3>&1
"""
COMMANDS = "\n".join((
    STUB, section("mode=", "[[ $EUID"), section("options=()", "base=/opt"),
    section("ports=(", "units=()"), STAGE,
    section('for port in "${ports[@]}"; do\n  profile=', '  files="$stage'),
    '  capture "$port" "$profile"\ndone',
    section('if [[ -n ${fallback:-} ]]; then\n  sha256sum', '\nfor port in '),
))
MODES = ("units", "managed", "queue", "managed-rc12", "queue-rc12")
PINS = {
    "rc9": "e9156a8b7b58dbf283080b8f78bba94b632deb5767b23646350259e86d640442",
    "rc10": "8def3630f027d09c3993e1ec4a4dd894ecd1081064c460335f6e4262fdc6f736",
    "rc11": "90610671d7a6725ff8dad18bafe33673db1eddc4dec5d4528f1e51a9478e111d",
    "rc12": "c9e1e99f5d1e491fb73fd7af729dd64a90eabc03e5d1f37392ce401e260fc245",
}


def commands(mode, missing=None):
    with TemporaryDirectory() as tmp:
        env = {f"{name.upper()}_ZIP": name for name in PINS if name != missing}
        result = subprocess.run(["/bin/bash", "-euo", "pipefail", "-c", COMMANDS, "guest", mode],
                                env=dict(env, PATH="", NGINX="proxy", out="."), cwd=tmp,
                                check=True, text=True, capture_output=True)
        return [line.removesuffix("\t").split("\t") for line in result.stdout.splitlines()]


class Guest(TestCase):
    def test_archive_selection_and_validation(self):
        for mode in MODES:
            writer, old = ("rc12", "rc11") if mode.endswith("-rc12") else ("rc10", "rc9")
            if mode == "units":
                old = ""
            args = commands(mode)[0]
            self.assertEqual(args, ["python3", "-B", "-", writer, "stage", old, mode])
            checks = [Mock() for _ in range(2 if old else 1)]
            with (self.subTest(mode=mode), patch.object(sys, "argv", args[2:]),
                  patch.object(reader, "_runtime", return_value="11.0.1"),
                  patch.object(edge, "stage", side_effect=[(None, verify) for verify in checks]) as stage):
                exec(VALIDATE, {})
                expected = [(Path("stage/writer"), Path(writer), PINS[writer])]
                if old:
                    expected.append((Path("stage/fallback"), Path(old), PINS[old]))
                self.assertEqual([(root, path, target.digest) for root, path, target in
                                  (call.args for call in stage.call_args_list)], expected)
                for verify in checks:
                    verify.assert_called_once_with()

    def test_installation_map_and_commands(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                _, *actual = commands(mode)
                if mode == "units":
                    expected = [["8100", "writer"], ["8101", "writer"],
                                ["isolated", "python3", "-B", "-m", "scripts.origin.managed", "."]]
                else:
                    expected = [["8100", "fallback"], ["8101", "writer"], ["8102", "fallback"]]
                    flags = ["--rc12"] if mode.endswith("-rc12") else []
                    if mode.startswith("queue"):
                        module = "scripts.origin.queued_switch"
                        args, replay = ["proxy", "."], "./queue.json"
                    else:
                        module = "scripts.origin.rollout"
                        pair = ["rc11", "rc12"] if flags else ["rc9", "rc10"]
                        args, replay = ["proxy", *pair, "."], "."
                    prefix = ["python3", "-B", "-m", module]
                    expected.extend([["isolated", *prefix, *args, *flags], [*prefix, "--replay", replay, *flags]])
                self.assertEqual(actual, expected)

    def test_unknown_mode_and_missing_pins(self):
        for mode in ("units-rc12", "rc12", "queue-rc11"):
            with self.assertRaises(subprocess.CalledProcessError):
                commands(mode)
        self.assertEqual(commands("units", missing="rc9"), commands("units"))
        for mode in MODES[1:]:
            for pin in (("rc11", "rc12") if mode.endswith("-rc12") else ("rc9", "rc10")):
                with self.subTest(mode=mode, missing=pin), self.assertRaises(subprocess.CalledProcessError):
                    commands(mode, missing=pin)
