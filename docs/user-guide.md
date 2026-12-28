# User guide

Open http://localhost:8002 and sign in with your work email. After 20 idle minutes you are signed out. Five wrong passwords in a row lock the account for 15 minutes.

The left menu shows only what your role can use. If something is refused, the message says which role can do it.

## Everyone

**Look up a batch.** Open **Batch Trace** and type a supplier, product, batch code or order number. Pick a batch to see where its stock is, who received it, which orders still hold it, and every movement. Warehouse staff and executives see "Restricted" in place of customer details.

**Report a problem.** Press **Flag an issue** on the dashboard. Choose the batch, check the locations shown, say where you found the problem and why. Saving puts the batch on hold at every warehouse straight away, and managers are notified.

**Download a report.** Open any report, press the three dots, then **Export**, and choose CSV or Excel. The file starts with who made it, when, and from what search.

## Warehouse staff

- **Receive a delivery:** Receive a Batch, then Add. Type the supplier's batch code exactly as printed. If less arrived than expected, enter both numbers. If the product needs an expiry date and the label has none, save it anyway: the batch waits on hold until a manager adds the date.
- **Send stock to another warehouse:** Transfers, then Add. It shows as "in transit" until the other warehouse presses **Confirm arrival** and enters what really came. A difference stays open for a manager.
- **Set stock aside:** Quarantine and Damage, then Add. Quarantined stock can come back later. Damaged stock can't be sold.
- **Correct a count:** Adjustments, then Add. Enter the change, such as -3, and the reason. Nothing changes until a manager approves.

## Dispatch staff

- **Take an order:** Customer Orders, then Add. Under the lines you see what is available now. Save, then press **Confirm order** to reserve stock. If there isn't enough, it reserves what exists and shows the rest as unallocated. If a product has none at all, the order can't be confirmed.
- **Send it:** open the order and press **Dispatch**. Batches are listed in the order they should be used. Change the quantities to match what really left. You can send part now and the rest later.
- **"Needs reallocation"** means a reserved batch was held, recalled or went out of date. Press **Reallocate stock** to swap in good stock.
- **Change or cancel:** use **Change quantity** or **Cancel order**. An order with anything already sent can't be cancelled, so lower its quantity.
- **Returned goods:** open the dispatch and press **Record a return**. The goods wait in quarantine for a manager.

## Recall reviewers

1. Open the batch in Batch Trace and add notes as you investigate.
2. Press **Recall report** and save. Read it on screen. A red "Incomplete" lists any missing records.
3. Press **Confirm report**, then **Export PDF**. If stock changed since you made it, press **Refresh figures** first.

Reports and notes are archived, never deleted.

## Managers

The dashboard counts what is waiting for you: recall decisions, transfer differences, adjustments, returns and missing dates.

- **Decide a recall:** open the case. It lists the stock, order lines and dispatches affected. **Confirm recall** blocks the batch for good. **Release batch** clears it and needs evidence. **Reverse recall** undoes a confirmed one, and the original stays in the history.
- **Approve the rest:** open the transfer, adjustment or return and use its button.
- **System History** shows who changed what, with old and new values. Nobody can edit it.

## Administrators

- **Add a person:** create the user at `/desk/user`, turn off "Send Welcome Email", set a password, then add a **User Access** row with a role, for all warehouses or one. Without that row they can't do anything.
- **Remove a person:** delete their User Access rows and disable the user.
- **Denied Requests** lists every refused attempt.
