# Technical notes

## High-level design

One Frappe Framework 16 app, `fdirt`, with MariaDB and Redis, run by Docker Compose.

| Container | Job |
|---|---|
| `tls`, `frontend` | nginx. HTTPS on 8402, plain HTTP on 8002. Both listen only on this computer |
| `backend` | The app, started from `fdirt/wsgi.py` |
| `websocket` | Live updates in open pages |
| `scheduler`, `worker` | Hourly expiry check, nightly backup, email queue |
| `db`, `redis` | Data, cache and sessions |
| `setup` | Creates or updates the site, then exits |

A request goes through nginx to a Frappe form or a function in `fdirt`. The function checks the role and warehouse, locks the product's stock, posts to the ledger, writes the history, and commits all of it together or none of it.

## Low-level design

**Ledger (`stock.py`).** `move()` is the only code that changes a quantity. It writes a Stock Movement (from place and state, to place and state, quantity, who, when, which record) and updates the matching Stock Balance. States are good, quarantine, damaged and in transit. "Available" is good stock that isn't reserved, held, recalled or out of date. `reconcile()` compares every balance with the sum of its movements.

**Simultaneous work.** Each action locks its products' rows, in a fixed order, before it reads stock. Two people can't take the same stock. Every form carries a unique request number, so a double click is recorded once.

**Orders (`orders.py`).** Confirming reserves the earliest expiry first, or the oldest receipt for undated products. Dispatching checks the batch again at that moment.

**Recalls (`recalls.py`).** A flag sets the batch status first, which alone blocks it everywhere, then marks each location. If a location can't be marked, the case shows "Pending Attention". `impact()` lists the stock, order lines and dispatches affected.

**Access (`access.py`).** User Access gives a role at all warehouses or one. Frappe checks roles on each record type, and our functions check role and warehouse again.

**History (`audit.py`).** Written in the same transaction as the change, so neither can exist without the other. Database triggers refuse updates and deletes on history and movements, even from direct SQL.

**Sign-in (`signin.py`).** Replaces Frappe's lockout, which counted 15 minutes from the first wrong password and locked a whole network address.

**Reports (`reports.py`, `food_recall/report/`).** Every run is stored with who, when and what search.

## Main records

| Record | Holds |
|---|---|
| Product, Supplier, Customer, Warehouse Location | Master records with permanent numbers |
| Supplier Batch | One supplier, product and code, with dates and status |
| Stock Balance, Stock Movement, Stock Reservation | The ledger |
| Batch Receipt, Stock Transfer, Stock Action, Stock Adjustment | What warehouse staff record |
| Customer Order, Dispatch, Customer Return | What dispatch staff record |
| Recall Case, Recall Decision, Recall Report, Investigation Note | Recall work |
| User Access, Audit Entry, Denied Request, Report Run | Access and history |

## Backups

The database is copied to `backups/` every night, and the newest 14 are kept. The computer must be on. Keep a copy somewhere else too.

Make one now:

```bash
docker compose exec worker bench --site fdirt.localhost execute fdirt.maintenance.backup
```

Restore into a separate site to check it:

```bash
./docker/restore.sh backups/FILE.sql.gz
```

Add `--replace` to put it over the live data. It asks first. Either way it then checks that every balance adds up and the history is still protected.
