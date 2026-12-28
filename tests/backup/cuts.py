"""Kill the process at every step of a restoration (5.c): ``python -m tests.backup.cuts <folder>``.

Each case runs in a child of its own that sends itself SIGKILL just before its n-th change to the
data directory, for n = 1, 2... until it gets to the end; a file that is written is also left just
created, without anything in it. An audit hook counts them, so that a step
added tomorrow is cut too. Then the program "starts" again, and what it finds has to be the whole
old installation or the whole new one. Prints how many cuts were made in each case.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any, Final

from app.backup import place

NAMES: Final = place._PLACED
CHANGES: Final = {"os.rename", "os.remove", "os.mkdir", "os.rmdir", "os.chmod"}
KEPT: Final[place.Name] = "install_id"


def database(path: Path, mark: str) -> bytes:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE account (a)")
        conn.execute("CREATE TABLE mark (a)")
        conn.execute("INSERT INTO mark VALUES (?)", (mark,))
        conn.commit()
    return path.read_bytes()


class Case:
    """An old installation (without a pepper.key, to see that one is added), and a new one (without
    provider keys, to see that they are removed) that keeps the identifier of the old."""

    def __init__(self, base: Path) -> None:
        self.root = base / "data"
        self.source = base / "source"
        for folder in (self.root, self.source):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(mode=0o700)
        self.old = {
            "caudal.db": database(base / "old.db", "old"),
            "caudal.db-wal": b"",
            "secret.key": b"old secret",
            "provider_keys.json": b"old keys",
            "install_id": b"old id",
        }
        new = {
            "caudal.db": database(base / "new.db", "new"),
            "secret.key": b"new secret",
            "pepper.key": b"new pepper",
        }
        for name, data in self.old.items():
            (self.root / name).write_bytes(data)
        for name, data in new.items():
            (self.source / name).write_bytes(data)
        (base / "old.db").unlink()
        (base / "new.db").unlink()
        self.new = {**new, "install_id": b"old id"}

    def leave(self) -> None:
        files: Any = {p.name: p for p in self.source.iterdir()}
        place.leave(self.root, files, [KEPT])

    def start(self) -> None:
        place.place_pending(self.root)

    def fail(self) -> None:
        assert place.give_up(self.root)

    def up(self) -> None:
        place.finish(self.root)

    def now(self) -> str:
        found = {n: (self.root / n).read_bytes() for n in NAMES if (self.root / n).exists()}
        if found == self.old:
            return "old"
        return "new" if found == self.new else f"a mix: {found}"

    def clean(self) -> bool:
        return not [p for p in self.root.iterdir() if p.name.startswith("restore")]


def cut(step: Callable[[], None], at: int, root: Path) -> bool:
    """Run ``step`` in a child that is killed before change ``at``; False if it got to the end."""
    child = os.fork()
    if child == 0:
        count, ours = 0, False

        def one() -> None:
            nonlocal count
            count += 1
            if count == at:
                os.kill(os.getpid(), signal.SIGKILL)

        def hook(event: str, args: tuple[Any, ...]) -> None:
            nonlocal ours
            if event in CHANGES:
                one()
            elif event == "open" and not ours and isinstance(args[2], int) and args[2] & os.O_CREAT:
                one()
                if count + 1 == at and not isinstance(
                    args[0], int
                ):  # just after: the file is there and has nothing yet
                    ours = True
                    os.close(os.open(args[0], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
                one()

        sync = os.fsync

        def fsync(fd: int) -> None:
            one()
            sync(fd)

        os.fsync = fsync
        sys.addaudithook(hook)
        try:
            step()
        except BaseException:  # noqa: BLE001 - told to the parent by the exit code
            os._exit(9)
        os._exit(0)
    _pid, status = os.waitpid(child, 0)
    if os.WIFSIGNALED(status):
        assert os.WTERMSIG(status) == signal.SIGKILL
        return True
    assert os.WEXITSTATUS(status) == 0, "the step failed"
    return False


def every(base: Path, before: str, step: str, then: Callable[[Case], None]) -> int:
    """``before``: the steps already done; ``step``: the one that is cut; ``then``: the check."""
    at = 1
    while True:
        case = Case(base)
        for name in before.split():
            getattr(case, name)()
        killed = cut(getattr(case, step), at, case.root)
        then(case)
        if not killed:
            return at - 1
        at += 1


def main(base: Path) -> dict[str, int]:
    left: set[str] = set()

    def after_leave(case: Case) -> None:
        assert case.now() == "old", case.now()  # it only gets ready
        case.start()
        left.add(case.now())
        case.up()
        assert case.clean()

    def goes_on(case: Case) -> None:
        case.start()
        assert case.now() == "new", case.now()
        case.up()
        assert case.now() == "new"
        assert case.clean()

    def after_finish(case: Case) -> None:
        assert case.now() == "new", case.now()
        case.start()
        case.up()
        assert case.now() == "new", case.now()
        assert case.clean()

    def goes_back(case: Case) -> None:
        case.start()
        if case.now() == "new":  # it was cut before it could say so: it fails again
            case.fail()
            case.start()
        assert case.now() == "old", case.now()
        case.start()
        assert case.now() == "old"
        assert case.clean()

    def stays_back(case: Case) -> None:
        case.start()
        assert case.now() == "old", case.now()
        assert case.clean()

    def killed_starting(times: int) -> str:
        """Starts that the system kills once the files are in place, and the one that follows."""
        case = Case(base)
        case.leave()
        for _ in range(times):
            case.start()
            assert case.now() == "new", case.now()
        case.start()
        return case.now()

    def twice(step: str, end: Callable[[Case], None], before: str) -> int:
        """A second cut in the start that follows the first."""
        total, first = 0, 1
        while True:
            second = 1
            while True:
                case = Case(base)
                for name in before.split():
                    getattr(case, name)()
                one = cut(getattr(case, step), first, case.root)
                two = one and cut(case.start, second, case.root)
                end(case)
                if not two:
                    break
                total += 1
                second += 1
            if not one:
                return total
            first += 1

    cuts = {
        "leave": every(base, "", "leave", after_leave),
        "place": every(base, "leave", "start", goes_on),
        "finish": every(base, "leave start", "up", after_finish),
        "give up": every(base, "leave start", "fail", goes_back),
        "go back": every(base, "leave start fail", "start", goes_back),
        "go back by itself": every(base, "leave start start start", "start", stays_back),
        "place, twice": twice("start", goes_on, "leave"),
        "go back, twice": twice("start", goes_back, "leave start fail"),
    }
    # one or two power cuts go on; the third start that does not get to serve was the last one
    assert [killed_starting(n) for n in (1, 2, 3)] == ["new", "new", "old"]
    assert left == {"old", "new"}, left  # before and after the decision
    return cuts


if __name__ == "__main__":
    sys.stdout.write("\n" + json.dumps(main(Path(sys.argv[1]))) + "\n")
