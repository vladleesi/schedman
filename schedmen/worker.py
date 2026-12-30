"""Sends planned posts. Only a committed "publishing" row allows a send, and silence never causes a blind repeat."""
import json
import logging
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from . import link, networks, posts
from .networks import RemoteError, Skew
from .rules import LATE, price
from .store import Problem, first, get_meta, notify, one, rows, set_meta, uid

SLOTS, RESERVED = 6, 2
PREPARING, SENDING = 2700, 180
STALE = 4*3600
MAX_TRIES = 200
CHECKS = (30, 120, 600, 3600, 21600)
CLOCK_WARN, CLOCK_STOP = 2, 60


class Lost(Exception):
    """Someone else owns this publication now, so this worker must stop touching it."""


def steady():
    """A clock that keeps counting while the computer sleeps and ignores time corrections."""
    if hasattr(time, "CLOCK_BOOTTIME"):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


class Clock:
    """Stops sending when the computer's time jumps or turns out wrong, until a network confirms it."""

    def __init__(self, store):
        self.store, self.trouble = store, ""
        self.offset = time.time()-steady()
        self.verified = store.practice
        self.next_check = -1.0

    def safe(self):
        """Whether posts may go out now. Never waits for the network, so it is safe inside a transaction."""
        offset = time.time()-steady()
        if abs(offset-self.offset) > CLOCK_WARN and not self.store.practice:
            self.verified, self.next_check = False, -1.0
        self.offset = offset
        self.trouble = "wrong" if self.verified and abs(Skew.value) > CLOCK_WARN else ""
        return self.verified and abs(Skew.value) <= CLOCK_STOP

    def refresh(self, done):
        """Ask a network for the time in the background: hourly, or each minute until one answers."""
        if self.store.practice or steady() < self.next_check:
            return
        self.next_check = steady()+60

        def run():
            try:
                if self.measure():
                    self.next_check = steady()+3600
                    done()
            finally:
                self.store.release()
        threading.Thread(target=run, name="clock", daemon=True).start()

    def measure(self):
        with self.store.read() as db:
            linked = [row["network"] for row in rows(db, "SELECT DISTINCT network FROM accounts WHERE token IS NOT NULL")]
        for network in linked:
            try:
                networks.measure_clock(network)
                self.verified = Skew.checked is not None
                return self.verified
            except httpx.HTTPError:
                continue
        return False


class Worker:
    def __init__(self, store, provider, now=time.time):
        self.store, self.provider, self.now = store, provider, now
        self.clock = Clock(store)
        self.stop, self.wake = threading.Event(), threading.Event()
        self.pulse, self.next_beat, self.next_renewal = None, 0.0, 0.0

    def poke(self):
        """Look again right away, for example after a post was planned."""
        self.wake.set()

    # Taking work

    def recover(self, everything=False):
        """Take back work from a worker that died. A send that was under way may have arrived."""
        now = self.now()
        with self.store.write() as db:
            for row in rows(db, """SELECT * FROM publications WHERE owner IS NOT NULL AND (lease<=? OR ?)""",
                            now, int(everything)):
                if row["state"] == "publishing":
                    self.unsure(db, row, "stopped")
                elif row["state"] == "preparing":
                    posts.finish(db, row, "retry", "stopped", wake=now)
                else:
                    db.execute("UPDATE publications SET owner=NULL,lease=NULL WHERE id=?", (row["id"],))

    def unsure(self, db, row, reason):
        posts.finish(db, row, "unconfirmed", reason, wake=self.now()+CHECKS[0], tries=0)
        notify(db, "sent:"+row["id"], "unconfirmed", row["profile"], network=row["network"], id=row["id"],
               title=one(db, "SELECT title FROM posts WHERE id=?", row["post"])["title"])

    def claim(self, urgent=False):
        """Take the next publication, one per account. `urgent` takes only work that is ready to send."""
        now = self.now()
        with self.store.read() as db:  # Usually there is nothing, and reading costs no disk write.
            if get_meta(db, "posting", "on") != "on" or not first(db, """SELECT 1 FROM publications
                    WHERE state IN ('scheduled','retry','unconfirmed') AND wake<=?""", now):
                return None
        with self.store.write() as db:
            row = first(db, """SELECT j.* FROM publications j JOIN accounts a ON a.id=j.account
                WHERE j.wake<=? AND j.owner IS NULL AND a.blocked<=?
                AND (j.state IN ('scheduled','retry') OR (j.state='unconfirmed' AND j.network IN ('bluesky','threads')
                     AND j.reason!='checked' AND a.health='ok'))
                AND NOT EXISTS(SELECT 1 FROM publications k WHERE k.account=j.account AND k.owner IS NOT NULL)
                AND (?=0 OR (j.ready=1 AND j.due<=?)) ORDER BY j.due,j.id LIMIT 1""", now, now, int(urgent), now)
            if not row:
                return None
            row["owner"] = uid()
            state = "unconfirmed" if row["state"] == "unconfirmed" else "preparing"
            db.execute("UPDATE publications SET state=?,owner=?,lease=?,revision=revision+1 WHERE id=?",
                       (state, row["owner"], now+PREPARING, row["id"]))
            row["revision"] += 1
            return row

    def next_due(self):
        with self.store.read() as db:
            row = db.execute("""SELECT min(max(j.wake,a.blocked)) FROM publications j JOIN accounts a ON a.id=j.account
                WHERE j.state IN ('scheduled','retry','unconfirmed') AND j.owner IS NULL AND
                (j.state!='unconfirmed' OR (j.network IN ('bluesky','threads') AND j.reason!='checked'))""").fetchone()
        return row[0]

    # Settling the outcome

    def mine(self, db, job, state="preparing"):
        row = first(db, "SELECT * FROM publications WHERE id=? AND owner=? AND state=? AND lease>?",
                    job["id"], job["owner"], state, self.now())
        if not row:
            raise Lost
        return row

    def close(self, job, state, reason="", held="preparing", **more):
        """Record an outcome, but only while this worker still owns the publication."""
        with self.store.write() as db:
            row = first(db, "SELECT * FROM publications WHERE id=? AND owner=?", job["id"], job["owner"])
            owned = row and row["state"] == held
            if not owned and state == "published":
                self.late_news(db, job, more)
            elif owned and state == "unconfirmed":
                self.unsure(db, row, reason)
            elif owned:
                posts.finish(db, row, state, reason, **more)
                if state in ("failed", "retry") and held == "publishing":
                    # A clear "no" costs nothing.
                    db.execute("DELETE FROM charges WHERE publication=?", (row["id"],))
                self.tell(db, dict(row, state=state, reason=reason))
        if not owned:
            raise Lost  # Only after the commit, so late proof isn't rolled back.

    @staticmethod
    def late_news(db, job, more):
        """The network confirmed after someone else took over. Keep the proof without undoing their decision."""
        row = first(db, "SELECT * FROM publications WHERE id=?", job["id"])
        if row and row["state"] == "unconfirmed":
            posts.finish(db, row, "published", "late", **more)
            db.execute("DELETE FROM notices WHERE topic=?", ("sent:"+row["id"],))
        elif row:
            posts.event(db, row["id"], "confirmed late", more.get("remote", ""))

    def tell(self, db, row):
        """Keep the owner's updates short: one per problem, one when a whole post is out."""
        name = one(db, "SELECT title FROM posts WHERE id=?", row["post"])["title"]
        if row["state"] in ("failed", "expired"):
            notify(db, "sent:"+row["id"], row["state"], row["profile"], network=row["network"], id=row["id"],
                   title=name, reason=row["reason"].split(":")[0])
        elif row["state"] == "published":
            db.execute("DELETE FROM notices WHERE topic=?", ("sent:"+row["id"],))
            family = rows(db, "SELECT network,state FROM publications WHERE post=? AND state!='cancelled'", row["post"])
            if all(item["state"] not in posts.OPEN and item["state"] != "publishing" for item in family):
                notify(db, "post:"+row["post"], "posted", row["profile"], title=name, id=row["id"],
                       networks=[item["network"] for item in family if item["state"] == "published"],
                       total=len(family))

    def deadline(self, job):
        return job["due"]+LATE[job["late"]]

    def again(self, job, reason, wait=0, held="preparing", keep=False):
        """Try later, unless the allowed delay ends first."""
        pause = max(wait, min(900, 10*2**min(job["tries"], 10)))+random.random()*3  # noqa: S311 - only spreads out retries
        if job["tries"] >= MAX_TRIES or self.now()+pause > self.deadline(job):
            self.close(job, "failed", "gave up", held)
            return
        more = {} if keep else dict(prepared=None, staged=None, ready=0)
        self.close(job, "retry", reason, held, wake=self.now()+pause, tries=job["tries"]+1, **more)

    # Doing the work

    def process(self, job):
        try:
            if job["state"] == "unconfirmed":
                self.look(job)
            else:
                self.publish(job)
        except Lost:
            pass
        except Exception as exc:  # noqa: BLE001 - one broken post must not stop the others
            # The message could carry private text or a token, so only its type is logged.
            logging.error("Sending stopped for %s: %s", job["id"], type(exc).__name__)
            try:
                self.close(job, "failed", "broken")
            except Lost:
                pass
        finally:
            self.poke()

    def hold(self, job, reason):
        with self.store.write() as db:
            self.mine(db, job)
            account = one(db, "SELECT * FROM accounts WHERE id=?", job["account"])
            link.hold(db, account, reason)

    def publish(self, job):
        if self.now() > self.deadline(job):
            self.close(job, "failed", "gave up") if job["tries"] else self.close(job, "expired", job["late"])
            return
        try:
            account, access = link.access(self.store, job["account"])
            fresh = job["prepared"] and self.now()-job["staged"] < STALE
            if fresh:
                prepared = json.loads(job["prepared"])
            else:
                with self.store.read() as db:
                    wrong = [words for _, words in posts.content_problems(
                        db, job["network"], job["text"], json.loads(job["media"]))]
                if wrong:
                    self.close(job, "failed", "content:"+wrong[0])
                    return
                prepared = self.provider.stage(job, account, access)
                with self.store.write() as db:
                    self.mine(db, job)
                    db.execute("UPDATE publications SET prepared=?,staged=?,ready=0 WHERE id=?",
                               (json.dumps(prepared), self.now(), job["id"]))
            if not (fresh and job["ready"]):
                self.provider.ready(account, access, prepared)
            if self.now() < job["due"]:
                self.close(job, "scheduled", wake=job["due"], ready=1)
                return
        except Problem as exc:
            if exc.kind in ("signin", "key", "setup"):
                self.hold(job, "signin")
            else:
                self.close(job, "failed", "content:"+str(exc))
            return
        except RemoteError as exc:
            self.refused(job, exc)
            return
        except (httpx.HTTPError, OSError):
            self.again(job, "unreachable")
            return
        self.dispatch(job, account, access, prepared)

    def dispatch(self, job, account, access, prepared):
        """Commit the intent to send, then send exactly once."""
        with self.store.write() as db:
            row = self.mine(db, job)
            now = self.now()
            if get_meta(db, "posting", "on") != "on" or not self.clock.safe():
                posts.finish(db, row, "retry", "waiting", wake=now+30, prepared=job["prepared"], ready=1)
                return
            if now > self.deadline(job):
                posts.finish(db, row, "expired", job["late"])
                self.tell(db, dict(row, state="expired", reason=job["late"]))
                return
            if job["network"] == "x" and not self.store.practice:
                cost = price(job["text"], json.loads(job["media"]))
                if posts.spent(db)+cost > posts.cap(db):
                    posts.finish(db, row, "blocked", "cap")
                    notify(db, "cap:"+posts.month(), "cap", job["profile"], cap=posts.cap(db))
                    return
                db.execute("INSERT OR REPLACE INTO charges VALUES(?,?,?,?)",
                           (job["id"], posts.month(), cost, int(price(job["text"]) != price(""))))
            db.execute("""UPDATE publications SET state='publishing',lease=?,sent=?,revision=revision+1 WHERE id=?""",
                       (now+SENDING, now, job["id"]))
            posts.event(db, job["id"], "publishing", at=now)
        held = "publishing"
        try:
            with self.store.read() as db:
                # A process that froze during the commit may have lost its turn.
                self.mine(db, job, held)
            key, address = self.provider.send(account, access, prepared)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            self.again(job, "unreachable", held=held, keep=True)
            return
        except RemoteError as exc:
            self.refused(job, exc, held)
            return
        except (httpx.HTTPError, OSError, Problem, KeyError, TypeError, ValueError):
            self.close(job, "unconfirmed", "silent", held)
            return
        self.close(job, "published", "", held, remote=key, url=address, confirmed=self.now())
        if job["network"] == "threads":
            self.find_address(job, access, key)

    def refused(self, job, exc, held="preparing"):
        """The network answered with an error."""
        if exc.meaning == "slow":
            wait = exc.wait or {"x": 900, "linkedin": 3600, "threads": 3600}.get(job["network"], 300)
            with self.store.write() as db:
                db.execute("UPDATE accounts SET blocked=? WHERE id=?", (self.now()+wait, job["account"]))
            self.again(job, "slow", wait, held, keep=True)
        elif exc.meaning == "down":
            if held == "publishing":
                self.close(job, "unconfirmed", "silent", held)
            else:
                self.again(job, "down")
        elif exc.meaning == "signin":
            with self.store.write() as db:
                row = self.mine(db, job, held)
                db.execute("DELETE FROM charges WHERE publication=?", (job["id"],))
                posts.finish(db, row, "blocked", "signin", sent=None, prepared=None, ready=0)
                link.hold(db, one(db, "SELECT * FROM accounts WHERE id=?", job["account"]), "signin")
        elif exc.meaning == "credit":
            with self.store.write() as db:
                row = self.mine(db, job, held)
                db.execute("DELETE FROM charges WHERE publication=?", (job["id"],))
                posts.finish(db, row, "blocked", "credit", sent=None, prepared=None, ready=0)
                notify(db, "credit", "credit", job["profile"], id=job["id"])
        else:
            self.close(job, "failed", "content:"+exc.words, held)

    def find_address(self, job, access, key):
        """The post is out already. Failing to learn its address must not change that."""
        try:
            address = self.provider.address(access, key)
        except (RemoteError, httpx.HTTPError, ValueError, TypeError):
            return
        if address:
            with self.store.write() as db:
                db.execute("UPDATE publications SET url=? WHERE id=? AND state='published'", (address, job["id"]))

    def look(self, job, access=None):
        """Ask a network that can prove it whether a silent send arrived. A clear "no" makes a repeat safe."""
        held = "unconfirmed"
        try:
            account, access = link.access(self.store, job["account"])
            found = self.provider.look(account, access, json.loads(job["prepared"]))
        except (Problem, RemoteError, httpx.HTTPError, KeyError, ValueError, TypeError):
            found = None
        with self.store.write() as db:
            if not first(db, "SELECT 1 FROM publications WHERE id=? AND owner=? AND state=?",
                         job["id"], job["owner"], held):
                raise Lost
            if found is None or (found is False and self.now()-job["sent"] < CHECKS[0]):
                last = job["tries"]+1 >= len(CHECKS)
                db.execute("""UPDATE publications SET owner=NULL,lease=NULL,tries=tries+1,wake=?,reason=?,
                              revision=revision+1 WHERE id=?""",
                           (self.now()+CHECKS[min(job["tries"]+1, len(CHECKS)-1)],
                            "checked" if last else job["reason"], job["id"]))
                posts.event(db, job["id"], "looked", "no answer")
                return found
            if found is False:
                posts.event(db, job["id"], "looked", "not there")
        if found is False:
            # The same record key or container is sent again, so the network can never show the post twice.
            job["tries"] = 1
            with self.store.write() as db:
                db.execute("DELETE FROM notices WHERE topic=?", ("sent:"+job["id"],))
            self.again(job, "not there", held=held, keep=True)
            return False
        self.close(job, "published", "found", held, remote=found[0], url=found[1], confirmed=self.now())
        if job["network"] == "threads":
            self.find_address(job, access, found[0])
        return True

    def renewals(self):
        """Renew access long before it ends, also for accounts with nothing planned."""
        now = self.now()
        with self.store.read() as db:
            soon = rows(db, """SELECT * FROM accounts WHERE token IS NOT NULL AND health='ok' AND network!='linkedin'
                               AND expires<=?""", now+7*86400)
            ending = rows(db, """SELECT * FROM accounts WHERE health='ok' AND network='linkedin' AND expires<=?""",
                          now+7*86400)
        with self.store.write() as db:
            for account in ending:
                notify(db, "account:"+account["id"], "ending", account["profile"], network="linkedin",
                       handle=account["handle"], at=int(account["expires"]))
        for account in soon:
            if self.stop.is_set():
                return
            if account["network"] != "threads" and account["expires"] > now+3600:
                continue
            try:
                link.access(self.store, account["id"])
            except (Problem, RemoteError) as exc:
                if isinstance(exc, Problem) or exc.meaning == "signin":
                    with self.store.write() as db:
                        link.hold(db, one(db, "SELECT * FROM accounts WHERE id=?", account["id"]), "signin")
            except httpx.HTTPError:
                continue

    def absence(self):
        """After a longer break, tell the owner how long nothing could be sent."""
        now = self.now()
        with self.store.write() as db:
            seen = float(get_meta(db, "beat", now))
            if now-seen > 600:
                missed = db.execute("""SELECT count(*) FROM publications WHERE due BETWEEN ? AND ?
                    AND state IN ('scheduled','retry','preparing')""", (seen, now)).fetchone()[0]
                if missed:
                    notify(db, f"off:{int(seen)}", "off", **{"from": int(seen), "to": int(now), "count": missed})
            set_meta(db, "beat", now)

    def beat(self):
        if time.monotonic() >= self.next_beat:
            self.next_beat = time.monotonic()+60
            with self.store.write() as db:
                set_meta(db, "beat", self.now())
            self.recover()

    def run(self):
        self.recover(everything=True)
        self.absence()
        with ThreadPoolExecutor(SLOTS, "sender") as pool:
            pending = set()
            while not self.stop.is_set():
                self.wake.clear()
                pause = 5.0
                try:
                    pending = {future for future in pending if not future.done()}
                    self.beat()
                    self.clock.refresh(self.poke)
                    if self.clock.safe():
                        while len(pending) < SLOTS and (job := self.claim(urgent=len(pending) >= SLOTS-RESERVED)):
                            pending.add(pool.submit(self.process, job))
                        if time.monotonic() >= self.next_renewal and len(pending) < SLOTS-RESERVED:
                            self.next_renewal = time.monotonic()+1800
                            if not self.store.practice:
                                pending.add(pool.submit(self.renewals))
                        due = self.next_due()
                        if due is not None:
                            # Work that is due but can't start yet waits for a poke, or for the next look.
                            pause = due-self.now() if due > self.now() else .5
                    self.pulse = time.monotonic()
                except Exception as exc:  # noqa: BLE001 - posting has to go on after a bad round
                    logging.error("Dispatcher round failed: %s", type(exc).__name__)
                    pause = 1.0
                self.wake.wait(min(5.0, max(.01, pause)))
