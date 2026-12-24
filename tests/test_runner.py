"""Run with python3 -m unittest discover -s tests. No Scala installation needed."""

import hashlib
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import unittest


RUNNER = Path(__file__).resolve().parents[1] / "instant-scala"

COMPILER = r"""#!/bin/bash
set -eu
[[ $1 == --power && $2 == package && $3 == --native-image && $4 == ./* ]]
[[ $5 == -f && $6 == -o && ! -e $7 && $PWD -ef $PROJECT ]]
echo building
echo "$4" >> "$ROOT/builds"
case ${MODE:-} in
    missing) exit 0 ;;
    directory) mkdir "$7"; exit 0 ;;
    empty) touch "$7"; chmod +x "$7"; exit 0 ;;
    symlink) ln -s /bin/echo "$7"; exit 0 ;;
    change) echo changed > "${CHANGE:-$4}" ;;
    delete) rm "$4" ;;
    pause) while [[ ! -e $ROOT/go ]]; do sleep 0.02; done ;;
esac
{
    echo '#!/bin/bash'
    printf 'echo %q\n' "$(head -1 "$4")"
    cat <<'APP'
if [[ ${CHECK_ARGS:-} ]]; then
    pwd -P
    printf '%s\0' "$@"
    /bin/cat
fi
exit "${EXIT_CODE:-0}"
APP
} > "$7"
[[ ${MODE:-} != noexec ]] && chmod +x "$7"
exit "${BUILD_EXIT:-0}"
"""


def executable(path, contents):
    path.write_text(contents)
    path.chmod(0o755)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "скрипты [1]"
        self.project.mkdir()
        self.source = self.project / "Main.scala"
        self.source.write_text("A")
        self.cache = self.project / ".scala-build" / "instant-scala"
        self.program = self.cache / self.source.name / hashlib.sha256(b"A").hexdigest() / "program"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        executable(self.bin / "scala-cli", COMPILER)
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}",
                        ROOT=str(self.root), PROJECT=str(self.project), CDPATH=".",
                        INSTANT_SCALA_CACHE_KEY="")

    def invoke(self, *args, status=0, stdin="", **env):
        result = subprocess.run([RUNNER, *args], env={**self.env, **env}, cwd=self.root,
                                input=stdin, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertFalse(list(self.cache.rglob(".build.*")))
        return result.stdout

    def builds(self):
        return (self.root / "builds").read_text().splitlines()

    def test_usage(self):
        self.invoke(status=1)
        self.invoke("missing", status=1)
        self.invoke(self.project, status=1)
        self.assertFalse(self.cache.exists())

    def test_arguments_stdin_stdout_exit_and_warm_path(self):
        args = ["", "a b", "a\nb", "'", "*", "--rebuild"]

        def check(path):
            result = self.invoke(path, *args, status=37, stdin="data", CHECK_ARGS="1", EXIT_CODE="37")
            self.assertEqual(result, f"A\n{self.root}\n" + "\0".join(args) + "\0data")

        check(self.source.relative_to(self.root))
        self.source.touch()
        self.env["PATH"] = str(self.bin)
        (self.bin / "scala-cli").unlink()
        self.invoke(self.source, status=1)
        for tool in ["sha256sum", "shasum"]:
            if shutil.which(tool):
                (self.bin / tool).symlink_to(shutil.which(tool))
                check(self.source)
                (self.bin / tool).unlink()
        self.assertEqual(len(self.builds()), 1)

    def test_path_resolution(self):
        other = self.root / "other"
        other.mkdir()
        (other / self.source.name).write_text("wrong")
        (self.project / "child").mkdir()
        (other / "link").symlink_to(self.project / "child")
        self.assertEqual(self.invoke("other/link/../Main.scala"), "A\n")
        for name in ["-test.scala", "back\\slash.sc", "Main.scala\n", "x" * 244 + ".scala"]:
            path = self.project / name
            path.write_text("B")
            self.assertEqual(self.invoke(path), "B\n")

    def test_failed_build_and_publication_then_rollback(self):
        self.invoke(self.source)
        self.source.write_text("B")
        self.assertEqual(self.invoke(self.source, BUILD_EXIT="42", status=42), "")
        executable(self.bin / "mv", "#!/bin/bash\nexit 73\n")
        self.assertEqual(self.invoke(self.source, status=73), "")
        self.source.write_text("A")
        self.assertEqual(self.invoke(self.source), "A\n")
        (self.bin / "mv").unlink()
        self.source.write_text("B")
        self.assertEqual(self.invoke(self.source), "B\n")
        self.source.write_text("A")
        self.assertEqual(self.invoke(self.source), "A\n")
        self.assertEqual(len(self.builds()), 4)

    def test_invalid_builds_and_changed_source(self):
        for mode in ["missing", "noexec", "empty", "directory", "symlink", "change", "delete"]:
            with self.subTest(mode=mode):
                self.source.write_text("A")
                self.assertEqual(self.invoke(self.source, MODE=mode, status=1), "")
                self.assertFalse(self.program.exists())

    def test_damaged_cache(self):
        self.invoke(self.source)
        self.program.chmod(0o644)
        self.assertEqual(self.invoke(self.source), "A\n")
        self.program.write_bytes(b"")
        self.assertEqual(self.invoke(self.source), "A\n")
        self.program.unlink()
        self.program.mkdir()
        self.invoke(self.source, status=1)
        self.assertEqual(list(self.program.iterdir()), [])
        self.program.rmdir()
        self.program.symlink_to("/bin/echo")
        self.invoke(self.source, status=1)
        self.assertEqual(len(self.builds()), 3)

    def test_inputs(self):
        helper = self.project / "helper file.scala"
        helper.write_text("one")
        resources = self.project / "data"
        resources.mkdir()
        jar = self.project / "test.jar"
        jar.write_bytes(b"\0a")
        self.source.write_text('A\n//> using file "helper file.scala"\n//> using resourceDir data\n//> using jar test.jar')
        self.invoke(self.source)
        self.invoke(self.source)
        helper.write_text("two")
        self.invoke(self.source)
        jar.write_bytes(b"\0b")
        self.invoke(self.source)
        (resources / "a").write_text("a")
        self.invoke(self.source)
        (resources / "a").rename(resources / "b")
        self.invoke(self.source)
        (resources / "b").unlink()
        self.invoke(self.source)
        self.assertEqual(len(self.builds()), 5)
        helper.write_text("three")
        self.invoke(self.source, MODE="change", CHANGE=str(helper), status=1)
        helper.unlink()
        self.invoke(self.source, status=1)

    def test_profile(self):
        for key in ["", "compiler-2", "compiler-2", ""]:
            self.invoke(self.source, INSTANT_SCALA_CACHE_KEY=key)
        self.assertEqual(len(self.builds()), 2)

    def start_build(self, mode="pause"):
        proc = subprocess.Popen([RUNNER, self.source], cwd=self.root, env=dict(self.env, MODE=mode),
                                start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(proc.wait, timeout=5)
        self.addCleanup((self.root / "go").touch)
        return proc

    def wait_for(self, marker):
        for _ in range(500):
            if (self.root / marker).exists():
                return
            time.sleep(0.01)
        self.fail(f"Timed out waiting for {marker}")

    def start_waiter(self):
        lock = shutil.which("flock") or shutil.which("lockf")
        executable(self.bin / Path(lock).name, f'#!/bin/bash\ntouch "$ROOT/waiting"\nexec "{lock}" "$@"\n')
        second = self.start_build(mode="")
        self.wait_for("waiting")
        return second

    def test_simultaneous_builds(self):
        first = self.start_build()
        self.wait_for("builds")
        second = self.start_waiter()
        (self.root / "go").touch()
        for proc in [first, second]:
            out, err = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 0, err)
            self.assertEqual(out, b"A\n")
        self.assertEqual(len(self.builds()), 1)

    def test_waiter_rechecks_source_after_publication(self):
        executable(self.bin / "mv", """#!/bin/bash
/bin/mv "$@" || exit 1
touch "$ROOT/published"
while [[ ! -e $ROOT/go ]]; do sleep 0.02; done
""")
        first = self.start_build(mode="")
        self.wait_for("published")
        self.source.write_text("B")
        second = self.start_waiter()
        self.source.write_text("C")
        (self.root / "go").touch()
        for proc, expected in [(first, b"A\n"), (second, b"C\n")]:
            out, err = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 0, err)
            self.assertEqual(out, expected)
        self.source.write_text("A")
        self.assertEqual(self.invoke(self.source), "A\n")
        self.assertEqual(len(self.builds()), 2)

    def test_term(self):
        for group in [False, True]:
            (self.root / "builds").unlink(missing_ok=True)
            proc = self.start_build()
            self.wait_for("builds")
            os.kill(-proc.pid if group else proc.pid, signal.SIGTERM)
            out, err = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 143, err)
            self.assertEqual(out, b"")
            self.assertFalse(self.program.exists())
            self.assertFalse(list(self.cache.rglob(".build.*")))

    def test_term_after_rename(self):
        executable(self.bin / "mv", '#!/bin/bash\n/bin/mv "$@" && kill -TERM "$PPID"\n')
        self.assertEqual(self.invoke(self.source, status=143), "")
        self.assertEqual(self.invoke(self.source), "A\n")
