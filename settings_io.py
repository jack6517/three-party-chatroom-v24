"""Atomic local non-secret settings writes, without sharing temporary names."""
import errno
import json
import os
from pathlib import Path
import tempfile
import time

class SettingsWriteError(OSError):
    def __init__(self, stage, exc=None):
        self.stage=stage
        self.os_errno=getattr(exc,"errno",None)
        self.os_winerror=getattr(exc,"winerror",None)
        self.code=("WinError "+str(self.os_winerror)) if self.os_winerror is not None else ("errno "+str(self.os_errno)) if self.os_errno is not None else "无错误码"
        # No config content, username, or raw path in user-facing text.
        super().__init__(f"本地设置保存失败（{stage}；{self.code}）")

def is_transient(exc):
    return getattr(exc,"winerror",None) in (5,32,33) or getattr(exc,"errno",None) in (errno.EACCES,errno.EPERM,errno.EBUSY)

def write_settings(path, data, *, sleep=time.sleep):
    path=Path(path);tmp=None;fd=None;stage="创建设置目录"
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        stage="写入临时文件"
        fd,tmp=tempfile.mkstemp(prefix="."+path.name+".",suffix=".tmp",dir=path.parent)
        with os.fdopen(fd,"w",encoding="utf-8",newline="\n") as f:
            fd=None
            json.dump(data,f,ensure_ascii=False,indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        stage="原子替换设置文件"
        # Windows antivirus/indexer or another open handle can briefly lock a file.
        for i in range(6):
            try:
                os.replace(tmp,path)
                tmp=None
                return
            except OSError as exc:
                if i==5 or not is_transient(exc):raise
                sleep(.12*(i+1))
    except OSError as exc:
        raise SettingsWriteError(stage,exc) from exc
    finally:
        if fd is not None:
            try:os.close(fd)
            except OSError:pass
        if tmp is not None:
            try:os.unlink(tmp)
            except OSError:pass
