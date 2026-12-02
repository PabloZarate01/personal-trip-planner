"""Read the structure of a trip's notes: what's missing, and later the itinerary and budget.

The notes are the source of truth; this package only reads them. Parsing is pure (see
``sections`` and ``missing``); ``load`` does the file reading.
"""
