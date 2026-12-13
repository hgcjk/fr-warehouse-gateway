"""Chronopost stub: implements the interface, every call says the channel is not enabled.

Adding the real channel later = a new adapter class here + a tariff file;
business code does not change.
"""

from app.carriers.stub import StubAdapter


class ChronopostAdapter(StubAdapter):
    code = "chronopost"
