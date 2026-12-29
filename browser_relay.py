"""Single-slot dispatch bridge; no model APIs or history access here.
V2.4.1 scoped return is authorized separately by App.edge_return, not by this delivery ACK.
An HTTP integration must bind localhost and validate its Host and Origin.
Pairing and current room session checks are the caller's responsibility.
"""
from dataclasses import dataclass
import secrets
import threading
import time
from urllib.parse import urlsplit

@dataclass
class Job:
    key: tuple
    instruction: str
    nonce: str
    created: float
    phase: str = "queued"
    result: str = ""
    reason: str = ""

class BrowserRelay:
    def __init__(self, *, clock=time.monotonic, max_age=30):
        self.clock=clock
        self.max_age=max_age
        self.lock=threading.RLock()
        self.token=secrets.token_urlsafe(32)
        self.owner=None
        self.path=None
        self.job=None
        self.enabled=False

    @staticmethod
    def valid_conversation(path):
        import re
        if not isinstance(path,str) or len(path)>500:
            return False
        u=urlsplit(path)
        return (u.scheme=="https" and u.netloc=="chatgpt.com" and
                not u.query and not u.fragment and
                re.fullmatch(r"/(?:g/[^/]+/)?c/[^/]+/?",u.path) is not None)

    def authenticated(self,token):
        return isinstance(token,str) and secrets.compare_digest(token,self.token)

    def pair(self,token,owner,path):
        """Owner is a random, extension-generated connection ID; path is explicit."""
        with self.lock:
            if not self.authenticated(token) or not isinstance(owner,str) or not 16<=len(owner)<=128 or not self.valid_conversation(path):
                return False
            if self.job is not None or (self.owner is not None and (owner,path)!=(self.owner,self.path)):
                return False
            self.owner,self.path=owner,path
            self.enabled=True
            return True

    def rearm_pairing(self):
        """Must be called through owner's local settings; revokes prior pairing."""
        with self.lock:
            if self.job is not None: raise RuntimeError("job still active")
            self.token=secrets.token_urlsafe(32)
            self.owner=self.path=None
            self.enabled=False
            return self.token

    def submit(self,key,instruction):
        with self.lock:
            if not self.enabled or self.job is not None or not isinstance(instruction,str) or not instruction:
                raise RuntimeError("browser not paired or already busy")
            self.job=Job(key,instruction,secrets.token_urlsafe(24),self.clock())
            return self.job.nonce

    def _authorized(self, token,owner,path):
        return self.enabled and self.authenticated(token) and (owner,path)==(self.owner,self.path)

    def _expire(self):
        j=self.job
        if j and not j.result and self.clock()-j.created>=self.max_age:
            j.reason="RELAY_TIMEOUT" if j.phase in ("claimed","permitted") else "RELAY_OFFLINE"
            j.result="uncertain" if j.phase in ("claimed","permitted") else "busy"
            j.phase="finished"

    def claim(self,token,owner,path):
        with self.lock:
            self._expire()
            j=self.job
            if not self._authorized(token,owner,path) or j is None or j.phase!="queued":
                return None
            j.phase="claimed"
            return {"nonce":j.nonce,"instruction":j.instruction}

    def _match(self,token,owner,path,nonce):
        return self._authorized(token,owner,path) and self.job is not None and self.job.nonce==nonce

    def permit(self,token,owner,path,nonce,check):
        """Check actual STOP/session/turn outside relay lock to avoid reverse lock ordering."""
        with self.lock:
            self._expire()
            if not self._match(token,owner,path,nonce) or self.job.phase!="claimed":
                return False
            key=self.job.key
        try: allowed=bool(check(key))
        except Exception: allowed=False
        with self.lock:
            self._expire()
            if not allowed or not self._match(token,owner,path,nonce) or self.job.phase!="claimed":
                return False
            self.job.phase="permitted"
            return True

    def finish(self,token,owner,path,nonce,result,reason=""):
        with self.lock:
            self._expire()
            if not self._match(token,owner,path,nonce) or self.job.phase not in ("claimed","permitted"):
                return False
            # A result of "sent" is accepted only following one explicit permit.
            if result not in ("sent","busy","failed","uncertain","canceled") or (result=="sent" and self.job.phase!="permitted"):
                return False
            self.job.phase="finished";self.job.result=result
            self.job.reason=reason if reason in ("DRAFT","GENERATING","IDLE_MISSING","IDLE_AMBIGUOUS","EDITOR_MISSING","EDITOR_AMBIGUOUS","TAB_CHANGED","FOCUS","RELAY_OFFLINE","RELAY_TIMEOUT") else ""
            return True

    def cancel(self):
        with self.lock:
            j=self.job
            if j and not j.result:
                j.result="uncertain" if j.phase=="permitted" else "canceled"
                j.phase="finished"

    def take_result(self,nonce):
        result=self.take_result_info(nonce)
        return result[0] if result else None

    def take_result_info(self,nonce):
        with self.lock:
            self._expire()
            if self.job is None or self.job.nonce!=nonce or not self.job.result:
                return None
            result=(self.job.result,self.job.reason)
            self.job=None
            return result
