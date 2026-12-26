"""Assets, house price indices, loans, loan payment links and net worth (SPEC 5.13, 7.6,
8.4 quater; phase 8c).

Services with a session. Reading needs `viewer`, writing `admin`; `guest` gets
``PermissionError("E_FORBIDDEN")`` from every method. Every write runs in one `BEGIN IMMEDIATE`
transaction that revalidates what it needs. Names of assets, loans and series are personal data:
never in logs or `audit_log`, which carry ids, enumerations, dates and counts only.
"""
