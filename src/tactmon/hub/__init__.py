"""Line hub: line-level settings, station pairing, data collection and line reports.

The hub is not a separate product: it is one of the stations (the same application) with `hub.enabled: true`.
Stations keep working on their own (cached config, local SQLite); the hub only adds line-wide settings on top
and receives every station's data for line analysis.
"""
