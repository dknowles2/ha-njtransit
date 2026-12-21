"""Errors raised by the NJ Transit client.

These are different classes on purpose, because callers handle them
differently. You can try a connection error again. Never try a bad request
again. A GraphQL error usually means that NJ Transit changed the endpoint.
"""

from __future__ import annotations


class NJTransitError(Exception):
    """Base class for all errors that this client raises."""


class NJTransitConnectionError(NJTransitError):
    """The client could not connect to the endpoint, or got a transport error.

    You can try again. Entities must become unavailable, and must not show old
    data.
    """


class NJTransitRequestError(NJTransitError):
    """The request was rejected before it got to GraphQL.

    The WAF in front of the endpoint rejects arguments written in the query
    text with ``{"status": 400, "message": "Malformed request"}``. This is not
    a GraphQL response. **Do not try again.** The error means that this client
    made a bad request, so another try sends the same bad request.
    """


class NJTransitAPIError(NJTransitError):
    """GraphQL returned errors.

    Usually the schema changed: a field has a new name, or it no longer has
    data. Another try does not help until someone updates the query.
    """


class NJTransitNotFoundError(NJTransitError):
    """The query worked, but the data was null.

    This is how the API reports an unknown station. Note that the trip
    planner gives the same result when there is really no service: both show
    as "unable to find trips". So a caller cannot tell a spelling mistake
    from a pair of stations with no service.
    """


class NJTransitAuthError(NJTransitError):
    """The RailData API rejected the credentials.

    **Do not try again.** ``getToken`` answered ``Authenticated: False``. This
    means that the username or password is wrong, or that the account cannot
    use production. Another try uses one of the ten token requests each day
    and gets the same answer. So callers must stop and ask for new
    credentials.
    """


class NJTransitQuotaError(NJTransitError):
    """The RailData API refused a request because of its daily limit.

    You can try again, but not soon: the counters go back to zero at midnight
    Eastern time. Callers must keep the data that they already have, and must
    not poll more often.
    """
