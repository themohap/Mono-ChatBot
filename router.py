"""
Router: takes an Incoming message (from channels.py), finds the business it belongs
to, runs the conversation engine and sends the replies.

Sessions (where each customer is in the booking flow) are kept in memory. If the
server restarts, a customer in the middle of booking simply starts again from the
menu. Confirmed bookings are never lost: they live in the Google Sheet.
"""

import logging
import re
import threading
import time
from collections import defaultdict

log = logging.getLogger("appointment_bot.router")

ACTION_RE = re.compile(r"^(confirm|cancel|resched):(\d+)$")


class Router:
    def __init__(self, registry):
        self.registry = registry
        self.sessions = {}                      # (business, channel, sender) -> session
        self._locks = defaultdict(threading.Lock)
        self._seen = {}                         # message id -> time first seen
        self._guard = threading.Lock()

    # -- helpers ----------------------------------------------------------------

    def _duplicate(self, message_id):
        """Meta re-sends a webhook if we are slow to answer; never process a message twice."""
        with self._guard:
            now = time.time()
            for mid in [m for m, t in self._seen.items() if now - t > 3600]:
                del self._seen[mid]
            if message_id in self._seen:
                return True
            self._seen[message_id] = now
            return False

    def prune_sessions(self, max_idle_hours=48):
        """Forget customers who have been silent for a long time (keeps memory small)."""
        with self._guard:
            for key, session in list(self.sessions.items()):
                biz = next((b for b in self.registry.businesses if b.id == key[0]), None)
                last = session.get("last_seen")
                if biz and last and (biz.bot.now() - last).total_seconds() > max_idle_hours * 3600:
                    del self.sessions[key]

    # -- main entry ---------------------------------------------------------------

    def handle(self, inc):
        """Process one incoming message. Never raises: a bug must not stop the webhook."""
        try:
            self._handle(inc)
        except Exception:
            log.exception("Error while handling message %s", inc.message_id)

    def _handle(self, inc):
        biz = self.registry.find(inc.channel, inc.account_id)
        if biz is None:
            log.warning("No business configured for %s account %s", inc.channel, inc.account_id)
            return
        if inc.callback_id and biz.telegram:
            biz.telegram.answer_callback_query(inc.callback_id)

        if inc.message_id and self._duplicate(
                f"{inc.channel}:{biz.id}:{inc.message_id}"):
            return

        key = (biz.id, inc.channel, inc.sender)
        with self._locks[key]:                  # one message at a time per customer
            session = self.sessions.get(key)
            if session is None:
                session = self.sessions[key] = biz.bot.new_session(inc.sender, inc.channel)
            action = ACTION_RE.match(inc.payload or "")
            try:
                if action:
                    replies = biz.bot.handle_action(session, action.group(1), int(action.group(2)))
                else:
                    replies = biz.bot.handle(session, inc.text)
            except Exception:
                log.exception("Engine error for %s", key)
                replies = [("customer", biz.bot.t(session["lang"], "error"))]
                session["state"], session["data"] = "MENU", {}
            lang = session["lang"]

        for recipient, text in replies:
            biz.deliver(inc.channel, inc.sender, recipient, text, lang)
