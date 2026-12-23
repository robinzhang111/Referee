"""Keep one running server per data directory with an OS-owned file lock."""

from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path

from app.media.storage import write_stream_atomic


def read_instance_metadata(data_dir):
    try:
        data = json.loads((Path(data_dir) / ".server.json").read_text(encoding="utf-8"))
        pid, port = data["pid"], data["port"]
        if type(pid) is int and pid > 0 and type(port) is int and 0 <= port <= 65535:
            return {"pid": pid, "port": port}
    except (OSError, TypeError, ValueError, KeyError):
        pass
    return None


class InstanceAlreadyRunning(RuntimeError):
    def __init__(self, data_dir):
        self.metadata = read_instance_metadata(data_dir)
        message = "该数据目录已有裁判复盘服务运行。"
        if self.metadata:
            message += f" PID {self.metadata['pid']}。"
            if self.metadata["port"]:
                message += f" 请访问 http://127.0.0.1:{self.metadata['port']}/"
        super().__init__(message)


def _lock(stream, *, release=False):
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK if release else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_UN if release else fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def instance_lock(data_dir, port=None):
    directory = Path(data_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    metadata_path = directory / ".server.json"
    # Keep the lock pathname even after release. Unlinking would allow another
    # process to lock a new inode while a waiter still holds the old handle.
    with (directory / ".server.lock").open("a+b") as stream:
        try:
            _lock(stream)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise InstanceAlreadyRunning(directory) from None
            raise
        try:
            if port is not None:
                data = json.dumps({"pid": os.getpid(), "port": port}).encode("utf-8")
                write_stream_atomic([data], metadata_path)
            yield
        finally:
            try:
                if port is not None:
                    metadata_path.unlink(missing_ok=True)
            finally:
                _lock(stream, release=True)


def main():
    from app.config import Settings

    try:
        with instance_lock(Settings().data_dir):
            pass
    except InstanceAlreadyRunning as error:
        print(error)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
