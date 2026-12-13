"""Side-by-side integrations: mirror another platform's data into EstateCore (read-only, one-way).

The other platform (Rent Manager, AppFolio, Buildium, ...) stays the system of record. EstateCore never
writes back to it. An organization in SHADOW mode additionally never charges, bills or collects, so a
client can evaluate EstateCore on live data without a single duplicate fee or payment.
"""
