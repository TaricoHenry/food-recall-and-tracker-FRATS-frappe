# Food Recall Tracker, Frappe version

Inventory, orders and recall tracing for a food distributor. It is one custom app, `fdirt`, on Frappe Framework 16. It doesn't use ERPNext.

## Start and stop

You need Docker Desktop running. From this folder:

```bash
docker compose up -d
```

Open http://localhost:8002, or https://localhost:8402 for the encrypted address (your browser will warn that its certificate is self-made). The first start takes under a minute once the image exists. Building the image from nothing takes 5 to 20 minutes and needs roughly 3 GB of free Docker memory.

```bash
docker compose stop
```

`docker compose down -v` also stops the app, but it **deletes all its data**. The next start loads fresh demo data.

On another computer, first copy `.env.example` to `.env`, change the passwords, and run `docker compose build`.

## Sign in

The demo has made-up records and these users. They share one password: `DEMO_PASSWORD` in the `.env` file.

| Email | Role | Can |
|---|---|---|
| warehouse@fdirt.example.com | Warehouse Staff | Receive, transfer, quarantine, ask for adjustments, flag |
| linden@fdirt.example.com | Warehouse Staff | The same, at Linden only |
| dispatch@fdirt.example.com | Dispatch Staff | Orders, dispatches, returns, flag |
| recall@fdirt.example.com | Recall Reviewer | Trace, notes, reports, flag |
| manager@fdirt.example.com | Operations Manager | All of that, plus approvals and recall decisions |
| executive@fdirt.example.com | Executive | View and flag, no customer contact details |
| admin@fdirt.example.com | FDIRT Administrator | Everything a manager can, plus users and access |

`Administrator` with `ADMIN_PASSWORD` is Frappe's own setup account. Use it for maintenance only.

The [user guide](docs/user-guide.md) covers each role's daily work.

## A five-minute tour

1. Sign in as **manager**. The dashboard shows open recalls, orders to reallocate and stock by warehouse.
2. Open **Batch Trace** and pick `BATCH-001`. You see where the stock is, who received it, and which orders still hold it.
3. Open **Customer Orders**, add one for Frozen Chicken from Georgetown, save, and press **Confirm order**. It skips the recalled batch and reserves a good one.
4. Press **Dispatch**, change the quantity if you like, and confirm.
5. Open **Recall Cases** and add one for the batch you just sent. Saving puts it on hold everywhere. Press **Confirm recall** and give a reason.
6. Press **Recall report**, save it, confirm it, and export the PDF.

To add a person, sign in as **admin**: create the user under `/desk/user`, turn off "Send Welcome Email", set a password, then add a **User Access** row with their role and location. A user without a User Access row can't do anything.

## Rules chosen where the documents disagree

- An order is refused if a product on it has no stock at all. Otherwise it reserves what exists and shows the rest as unallocated.
- A batch missing a required expiry date is saved, but on hold until a manager corrects it.
- Staff ask for stock adjustments and a manager approves them. A manager can approve their own request, and the history shows that.
- Flagging holds the batch at every location. Quarantine, damage and location holds affect one location.
- Only managers and administrators confirm, release or reverse a recall. A release or reversal also needs evidence.
- A recalled batch can't be moved. A held one can be moved by a manager with a reason.
- An order with any dispatch can't be cancelled. Lower its quantity instead.

## Tests

[REQUIREMENTS.md](REQUIREMENTS.md) lists every requirement, use case flow, rule and target with the tests that prove it. A test fails if any of them has none. The tests use their own site, so demo data isn't touched.

Server tests, about two minutes:

```bash
docker compose run --rm --no-deps -T setup bash /test.sh
```

Browser tests click through each use case. They need Node and Google Chrome, and `npm install` in `e2e` the first time:

```bash
npm --prefix e2e test
```

Speed tests: `quick` takes a minute, `p1` 30 minutes, `p4` 6 hours. Results are in [docs/measurements.md](docs/measurements.md).

```bash
./docker/load.sh quick
```

## Where things are

| Path | What |
|---|---|
| `apps/fdirt/fdirt/stock.py` | The stock ledger. Every quantity change goes through it |
| `apps/fdirt/fdirt/orders.py` | Reserving, dispatching, returns |
| `apps/fdirt/fdirt/recalls.py` | Hold, confirm, release, reverse |
| `apps/fdirt/fdirt/trace.py`, `reports.py` | Tracing, dashboard, recall report, PDF |
| `apps/fdirt/fdirt/access.py`, `audit.py` | Who may do what, and the history |
| `apps/fdirt/fdirt/food_recall/` | Record types, forms, pages and reports |
| `apps/fdirt/fdirt/signin.py`, `maintenance.py` | Account lockout, backups |
| `apps/fdirt/fdirt/demo.py` | Demo data |
| `docs/technical-notes.md` | How it is designed, and backups |

After changing Python or JavaScript, run `docker compose restart backend worker`. After changing a record type's JSON, run `docker compose up -d --force-recreate setup` first.

## Before real use

This runs on one computer for one person to try. For real use you would still need:

- **A real certificate.** The one on 8402 is self-made. Then close the plain HTTP port.
- **Backups kept elsewhere.** A nightly copy goes to the `backups` folder on this computer only. See the [technical notes](docs/technical-notes.md#backups).
- **Email.** No mail server is set up, so there are no password reset or alert emails. Managers see alerts in the app.
- **Your own passwords**, and `LOAD_DEMO=0` in `.env` before the first start.
