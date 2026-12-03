"""A local assistant binding. Its turns are dispatched by the durable mailbox."""

from uuid import uuid4

from ..errors import HubError
from .backend import Capabilities, OpenedSession, ResumedSession


def parse_external(_keys):
    raise ValueError("use orbit-hub agents add-external to register an external installation")


def backend(_settings, _agent, _instructions):
    return ExternalBackend()


class ExternalBackend:
    capabilities = Capabilities(images=False, resume=True, history=True, voice=False)

    def connection(self, device, device_name, on_event):
        return ExternalConnection()


class ExternalConnection:
    def __init__(self):
        self.epoch = str(uuid4())
        self.connected = False
        self.live_sessions = set()

    async def open(self):
        self.connected = True

    async def close(self):
        self.connected = False
        self.live_sessions.clear()

    async def create_session(self):
        session = str(uuid4())
        self.live_sessions.add(session)
        return OpenedSession(session, session)

    async def resume_session(self, stored_id, history=None):
        self.live_sessions.add(stored_id)
        return ResumedSession(stored_id, stored_id, None, False)

    async def prompt(self, session_id, blocks):
        raise HubError("external_dispatch_required", "External turns use the durable mailbox")

    async def cancel(self, session_id):
        # Device revocation is enforced durably by the hub; Stop names its turn
        # through Controls and does not go through a backend session.
        return None

    async def turn_stopped(self, session_id):
        return False

    async def respond_permission(self, session_id, request_id, *, choice):
        raise HubError("interaction_not_found", "This external agent has no permission request")

    async def respond_clarification(self, session_id, request_id, answer, question_id):
        raise HubError("interaction_not_found", "This external agent has no clarification request")
