"""GraphQL operations for the NJ Transit endpoint.

Each operation here has a **name** and gets its arguments through
`variables`. This is not a choice of style. A WAF is in front of the endpoint,
and it rejects arguments written in the query text with
``{"status":400,"message":"Malformed request"}``, which is not a GraphQL
response. See SPEC §3.2.

Each field selection is fixed on purpose, and is the same as the one that
njtransit.com sends. Do not add a field without evidence that the server
fills it. If a field cannot be null in the schema but is null in the data,
the *whole* response becomes null, not only that field.
``getTrainStations { latitude }`` returns ``data: null`` for this reason.
See SPEC §3.1.

``scripts/extract_ops.py`` gets these operations again from the site's
JavaScript bundles. Introspection is off, so that script is the only way to
compare them with the live site.
"""

from __future__ import annotations

from dataclasses import dataclass

ENDPOINT = "https://www.njtransit.com/api/graphql/graphql"


@dataclass(frozen=True)
class Operation:
    """A named GraphQL operation that is ready to send with POST."""

    name: str
    """The operation name, sent as ``operationName``."""

    document: str
    """The query document."""

    root_field: str
    """The field under ``data`` that holds the data of this operation."""


SYSTEM_STATUS = Operation(
    name="SystemStatus",
    root_field="getSystemStatus",
    document="""
query SystemStatus {
  getSystemStatus {
    abbreviation
    message
    msg_richtext
    msg_url
    service
    advisoryAlert
  }
}
""",
)

# The query asks for `stops` because the site asks for it, but the board
# never fills it (see SPEC §2.2). Keep it. Then, if NJ Transit changes this
# later, the change shows in the fixtures, and nobody has to change the query
# to find it.
DEPARTURE_BOARD = Operation(
    name="TrainDepartureScreens",
    root_field="getTrainDepartureScreens",
    document="""
query TrainDepartureScreens($station: String!) {
  getTrainDepartureScreens(station: $station) {
    items {
      background
      color
      departureDate
      destination
      inlineMessage
      line
      lineAbbreviation
      status
      track
      trainID
      stops {
        departed
        dropOff
        name
        status
        time
      }
      capacity {
        sections {
          position
          cars {
            color
            number
          }
        }
      }
    }
    bannerMsg
    fullScreenMsg
  }
}
""",
)

STATIONS = Operation(
    name="TrainScheduleStationsRailForDV",
    root_field="getTrainScheduleStationsRailForDV",
    document="""
query TrainScheduleStationsRailForDV {
  getTrainScheduleStationsRailForDV {
    title
    pentaStationID
    accessible
  }
}
""",
)

NEAREST_STATIONS = Operation(
    name="DVCloseStation",
    root_field="getTrainScheduleStationsRailForDVClose",
    document="""
query DVCloseStation($_latLong: String!) {
  getTrainScheduleStationsRailForDVClose(_latLong: $_latLong) {
    title
    pentaStationID
    accessible
    distance
  }
}
""",
)

# Station coordinates. The station list does not include them, and you cannot
# add them to it (SPEC §3.1). This is a trip planner operation that we use for
# a different purpose. When you give it a station title, it returns that
# station at 0.0 miles, with the stations near it. See SPEC §3.9. It also
# tells why the code must use only an exact title match: for an unknown
# title, the operation returns real stations miles away. So `rows[0]` would
# give a wrong answer with no error.
STATION_COORDINATES = Operation(
    name="TripPlannerAlternates",
    root_field="getTripPlannerAlternates",
    document="""
query TripPlannerAlternates($title: String!, $_latLong: String) {
  getTripPlannerAlternates(title: $title, _latLong: $_latLong) {
    title
    distance
    latitude
    longitude
  }
}
""",
)

TRAIN_LINES = Operation(
    name="TrainLines",
    root_field="getTrainLines",
    document="""
query TrainLines {
  getTrainLines {
    id
    title
    abbreviation
  }
}
""",
)

# In practice, the planner needs all of these arguments. If you do not send
# `date` or `time`, it fails with a general "unable to find trips" error. That
# error is the same as for a real "no service" result. See SPEC §2.5.
TRIP_PLANNER = Operation(
    name="TripPlannerSchedule",
    root_field="getTripPlannerSchedule",
    document="""
query TripPlannerSchedule(
  $origin: String!
  $destination: String!
  $timeOption: String
  $date: String
  $time: String
  $accessible: Boolean
  $travelMode: String
  $maxWalkingDistance: String
  $minimizeTime: String
) {
  getTripPlannerSchedule(
    origin: $origin
    destination: $destination
    timeOption: $timeOption
    date: $date
    time: $time
    accessible: $accessible
    travelMode: $travelMode
    maxWalkingDistance: $maxWalkingDistance
    minimizeTime: $minimizeTime
  ) {
    duration
    legs {
      block
      route
      routeType
      onStopDescription
      onStopTime
      offStopDescription
      offStopTime
    }
  }
}
""",
)

# v1 did not use this. We kept it because we checked it against the live
# endpoint. So the stop tracking for each train starts from a query that we
# know works, not from a guess. A wrong field selection here would make the
# whole response null (SPEC §3.1), and this prevents that mistake.
STOP_LIST = Operation(
    name="TrainStopList",
    root_field="getTrainStopList",
    document="""
query TrainStopList($train: String!) {
  getTrainStopList(train: $train) {
    departed
    dropOff
    name
    status
    time
  }
}
""",
)

# The default values that the site sends, except `travelMode`. The schema
# declares `accessible` as Boolean, but njtransit.com sends the strings
# "true"/"false". The endpoint accepts the Boolean form, so use it.
TRIP_PLANNER_DEFAULTS = {
    "timeOption": "D",
    "accessible": False,
    "travelMode": "C",
    "maxWalkingDistance": "1.00",
    "minimizeTime": "T",
}

TRAVEL_MODE_SITE_DEFAULT = "BCTLXR"
"""The value that njtransit.com sends: bus, rail, PATH, light rail, subway,
ferry.

This integration does not send this value. It sends ``"C"``, commuter rail
only, because :class:`~..coordinator.RouteCoordinator` keeps only direct
trains. So it removes all trips that the other modes give. A full-day query,
Short Hills to New York Penn:

===========  =====  =======================================
travelMode   calls  what the extra modes add
===========  =====  =======================================
``BCTLXR``      24  bus and subway itineraries, all dropped
``CT``          21  PATH itineraries, all dropped
``C``           18  nothing to drop
===========  =====  =======================================

The planner gives exactly three trips for each call (SPEC §2.6). So each trip
that the code will remove takes the place of a direct train. Thus a smaller
set of modes needs fewer calls *and* finds more trains. This is not usual, so
we note it here: 18 calls and not 24, and more of the trains that we need.

The other modes also make the trips that they return worse. With the site's
value, the planner gave train 880 as Hoboken, then the 126 bus to Port
Authority, then the subway. On no page did it show the rail trip with a
change at Newark Broad Street, which gets to Penn Station 24 minutes
earlier.
"""

PLANNER_DATE_FORMAT = "%m/%d/%Y"
"""The endpoint rejects all other formats. An ISO date gives HTTP 500. See
SPEC §2.5."""

PLANNER_TIME_FORMAT = "%I:%M %p"
"""Twelve-hour time, for example ``09:30 AM``. The endpoint accepts a leading
zero. The code does not use ``%-I``, because it does not work on all
platforms."""

RAIL_ROUTE_TYPE = "C"
"""``routeType`` for commuter rail. Bus is ``B``, PATH ``T``, light rail
``L``, NYC subway ``X``, walking ``W``."""

WALK_ROUTE_TYPE = "W"
"""``routeType`` for a walk between two stops.

These legs have no block and no ``offStopTime``. You do not ride them, so they
do not make a trip into a trip with a change."""
