import multiprocessing

import pytest

import find_new_issue as finder
from . import test_needle
from . import test_remove_children
from . import test_remove_one


@pytest.fixture
def search(monkeypatch):
    event = multiprocessing.Event()
    monkeypatch.setattr(finder, "_found", event)
    monkeypatch.setattr(finder, "kinds", ["example"])
    return event


def test_found_issue_is_minimized_after_probe(monkeypatch, search):
    calls = []

    def probe(seed):
        calls.append(("probe", seed))
        return "source"

    def minimize(seed, source):
        calls.append(("minimize", seed, source))
        return "minimal"

    monkeypatch.setitem(finder.algorithms, "example", finder.Algorithm(probe, minimize))
    issue = finder.try_seed(123, quiet=True)
    assert issue == finder.FoundIssue("example", 123, "source")
    assert calls == [("probe", 123)]
    assert search.is_set()
    assert finder.try_seed(124) is None
    assert finder.minimize_issue(issue) == "minimal"
    assert calls == [("probe", 123), ("minimize", 123, "source")]


def test_success_keeps_search_running(monkeypatch, search):
    monkeypatch.setitem(
        finder.algorithms, "example", finder.Algorithm(lambda seed: None, None)
    )
    assert finder.try_seed(123, quiet=True) is None
    assert not search.is_set()


def test_generation_error_includes_seed_and_output(monkeypatch, search):
    def probe(seed):
        print("generator details")
        raise ValueError("generation failed")

    monkeypatch.setitem(finder.algorithms, "example", finder.Algorithm(probe, None))
    with pytest.raises(RuntimeError, match="seed 123") as error:
        finder.try_seed(123, quiet=True)
    assert "generator details" in str(error.value)
    assert isinstance(error.value.__cause__, ValueError)
    assert not search.is_set()


@pytest.mark.parametrize(
    "module,kind,check",
    [
        (test_needle, "needle", "try_find_needle"),
        (test_remove_one, "remove_one", "try_remove_one"),
        (test_remove_children, "remove_children", "try_remove_children"),
    ],
)
def test_probes_return_failures_without_saving(monkeypatch, module, kind, check):
    seeds = []

    def generate(seed, **kwargs):
        seeds.append(seed)
        return "value"

    def fail(source):
        raise AssertionError("regression")

    monkeypatch.setattr(module, "generate", generate)
    monkeypatch.setattr(module, check, fail)
    source = getattr(module, f"probe_{kind}")(123)
    assert seeds == [123]
    assert source is not None
    compile(source, "<sample>", "exec")
    assert getattr(module, f"{kind}_bug_found")(source)
    assert not getattr(module, f"{kind}_bug_found")("def")

    def minimize(source, checker):
        assert checker(source)
        assert not checker("def")
        return "minimal"

    monkeypatch.setattr(module, "minimize", minimize)
    assert getattr(module, f"minimize_{kind}")(123, source) == "minimal"


@pytest.mark.parametrize(
    "module,kind,check",
    [
        (test_needle, "needle", "try_find_needle"),
        (test_remove_one, "remove_one", "try_remove_one"),
        (test_remove_children, "remove_children", "try_remove_children"),
    ],
)
def test_probes_return_none_on_success(monkeypatch, module, kind, check):
    monkeypatch.setattr(module, "generate", lambda seed, **kwargs: "value")
    monkeypatch.setattr(module, check, lambda source: None)
    assert getattr(module, f"probe_{kind}")(123) is None


def test_seed_replay_saves_and_stages_sample(monkeypatch, tmp_path):
    import hashlib
    import runpy
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    script = tmp_path / "find_new_issue.py"
    shutil.copy(Path(finder.__file__), script)
    (tmp_path / "tests").mkdir()
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(test_needle, "probe_needle", lambda seed: "original")
    monkeypatch.setattr(test_needle, "minimize_needle", lambda seed, source: "needle\n")
    monkeypatch.setattr(
        sys, "argv", [str(script), "--force", "--kind", "needle", "--seed", "123"]
    )
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(script), run_name="__main__")
    assert result.value.code == 0
    digest = hashlib.sha256(b"needle\n").hexdigest()
    sample = tmp_path / "tests" / "needle_samples" / f"{digest}.py"
    assert sample.read_text() == "needle\n"
    staged = subprocess.run(
        ["git", "diff", "--cached", "--name-only"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert staged.stdout.strip() == sample.relative_to(tmp_path).as_posix()


@pytest.mark.parametrize("legacy", [False, True])
def test_shutdown_terminates_running_workers(legacy):
    import time
    from concurrent.futures import ProcessPoolExecutor
    from concurrent.futures.process import BrokenProcessPool

    class LegacyExecutor(ProcessPoolExecutor):
        terminate_workers = None

        # Python 3.8 does not accept cancel_futures.
        def shutdown(self, wait=True):
            return super().shutdown(wait=wait)

    executor_type = LegacyExecutor if legacy else ProcessPoolExecutor
    executor = executor_type(max_workers=1, mp_context=finder.multiprocessing_context())
    future = executor.submit(time.sleep, 30)
    processes = list(executor._processes.values())
    try:
        finder.shutdown_executor(executor, terminate=True)
        with pytest.raises(BrokenProcessPool):
            future.result(timeout=5)
        for process in processes:
            process.join(timeout=5)
            assert not process.is_alive()
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
                process.join()
        executor.shutdown(wait=True)


def test_shutdown_after_success_supports_python38():
    from concurrent.futures import ProcessPoolExecutor

    class LegacyExecutor(ProcessPoolExecutor):
        def shutdown(self, wait=True):
            return super().shutdown(wait=wait)

    executor = LegacyExecutor(
        max_workers=1, mp_context=finder.multiprocessing_context()
    )
    try:
        assert executor.submit(abs, -1).result(timeout=5) == 1
    finally:
        finder.shutdown_executor(executor, terminate=False)


def test_precheck_uses_valid_pytest_arguments(monkeypatch):
    import runpy
    import subprocess
    import sys
    from pathlib import Path

    real_run = subprocess.run
    prechecks = []

    def run(command, **kwargs):
        if command[0] == "git":
            return subprocess.CompletedProcess(command, 0, stdout="")
        prechecks.append(command)
        # Exercise pytest's argument parser without recursively running tests.
        return real_run(
            [*command, "--collect-only", str(Path(__file__).resolve())],
            cwd=kwargs["cwd"],
            capture_output=True,
            text=True,
            check=True,
        )

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(test_needle, "probe_needle", lambda seed: None)
    monkeypatch.setattr(
        sys, "argv", [finder.__file__, "--kind", "needle", "--seed", "123"]
    )
    with pytest.raises(SystemExit) as result:
        runpy.run_path(finder.__file__, run_name="__main__")
    assert result.value.code == 0
    assert len(prechecks) == 1
