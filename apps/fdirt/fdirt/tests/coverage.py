"""Every requirement, use case flow, rule and target, and the tests that prove each one.

A test claims an ID by having it in its name (`test_fr001_...`, `test_nfr_s1_...`) or in a comment
line that starts with `Covers:`. `test_coverage.py` fails if an ID has no test.

    python3 apps/fdirt/fdirt/tests/coverage.py > REQUIREMENTS.md
"""

import re
from pathlib import Path

HERE = Path(__file__).parent
APP = HERE.parents[1]

STATEMENTS = """
# Product features
PF-1 Product and supplier records
PF-2 Supplier batches are received and recorded
PF-3 Stock is kept by warehouse, and transfers are recorded
PF-4 Customer orders are created, viewed and updated
PF-5 Orders are dispatched with the batch that was used
PF-6 A batch can be traced to customers
PF-7 Remaining stock of a batch is shown
PF-8 A recall report is reviewed and exported
PF-9 Stock is adjusted, held, quarantined or marked damaged
PF-10 Recall workflow: flag, hold, decide, reverse
PF-11 An order for a product with no stock is refused
PF-12 Access depends on role
PF-13 History of key actions
PF-14 Dashboard
# Records
FR-001 Each product has one SKU that no other product has
FR-002 Products are saved with SKU, name, unit and storage notes
FR-003 A product says whether it needs an expiry date
FR-004 Suppliers are saved, found and linked to their batches
FR-005 Identifiers never change
FR-006 A duplicate SKU is refused and the existing product shown
FR-007 Products and suppliers can be viewed and updated
FR-008 Used records become inactive instead of deleted
FR-009 Only chosen roles create and change records
FR-010 Partial search on code and name
# Receiving
FR-011 A batch is one supplier, one product and one code
FR-012 The supplier's code is kept exactly, zeros included
FR-013 A receipt records every intake detail
FR-014 The person who recorded it is kept
FR-015 A known batch can be delivered again
FR-016 A batch belongs to one product, a product has many batches
FR-017 Moving or changing stock never makes a new batch
FR-018 Expiry and best-before dates are separate
FR-019 A missing required expiry date puts the batch on hold
FR-020 Only what arrived is counted, with the difference shown
FR-021 A receipt with a missing detail is refused by name
FR-022 Zero, negative or non-number quantities are refused
FR-023 A receipt appears in the movement history
# Stock
FR-024 Stock by warehouse equals the sum of its batches
FR-025 One batch can be in several places
FR-026 Warehouse staff transfer without approval
FR-027 Sent stock is in transit until received
FR-028 Only what arrives becomes available
FR-029 A manager resolves transfer differences with a reason
FR-030 Adjustments need a reason and a manager's approval
FR-031 The original record stays after a correction
FR-032 Damaged stock stays visible but unavailable
FR-033 Withheld stock lowers what is available
FR-034 Held stock moves only with a manager's approval
FR-035 Quarantine release needs a manager, reason and evidence
FR-036 Quantities can be adjusted per batch and place
FR-037 Every movement records type, quantity, time, person and places
FR-038 The quantity shown is worked out from movements
FR-039 Stock never goes below zero
FR-040 The same submission is recorded once
FR-041 Full movement history, oldest first
# Orders
FR-042 Customers are saved and found
FR-043 An order has customer, date, status, products and quantities
FR-044 Ordered, dispatched and outstanding are shown per line
FR-045 Every order has its own number
FR-046 The order status follows what happened
FR-047 Confirming reserves stock, a draft does not
FR-048 A short line reserves what there is and shows the rest
FR-049 Reserved stock can't be reserved twice
FR-050 Only a dispatch lowers stock on hand
FR-051 Cancelling or reducing frees the stock
FR-052 An order can be cancelled before dispatch
FR-053 Finished orders and dispatches are never removed
FR-054 Returns wait in quarantine for a manager
FR-055 Orders are found by customer, number, status and date
# Dispatch
FR-056 Open orders can be dispatched in full or in part
FR-057 The batch, place and quantity sent are required
FR-058 Stock is checked again when the dispatch is saved
FR-059 Earliest expiry is offered first
FR-060 Undated products go first in, first out
FR-061 Expired, held and recalled batches are never offered
FR-062 A refused date is named
FR-063 An order whose reserved batch became unusable is flagged
FR-064 Sending more than there is is refused, the rest can go
# Recalls
FR-065 Any staff member can flag a batch
FR-066 A flag holds the batch everywhere at once
FR-067 A held batch can't be dispatched
FR-068 Who flagged and who decided is kept
FR-069 A flag needs a batch, a place and a reason
FR-070 A hold that failed somewhere is shown as pending attention
FR-071 A confirmed recall can be reversed without losing it
# Tracing
FR-072 A batch is found by supplier, product or code
FR-073 Supplier, product, batch and place status are shown
FR-074 Movements between places are shown
FR-075 Customers who received it are listed
FR-076 Orders still waiting are listed
FR-077 Investigation notes can be added
FR-078 A batch never sent shows an empty result and its stock
# Reports
FR-079 A recall report has every part
FR-080 Outstanding orders are listed separately
FR-081 The report is reviewed on screen before it is confirmed
FR-082 PDF export
FR-083 CSV export
FR-084 Excel export
FR-085 Reports show who made them, when, and from what search
FR-086 A report with missing records is marked incomplete
FR-087 A failed export says so and can be tried again
# Access and history
FR-088 Several roles, given for all places or one
FR-089 Nothing works without signing in
FR-090 People can do only what their role allows
FR-091 Customer details are hidden from warehouse staff
FR-092 Only managers decide recalls and exceptions
FR-093 A refusal says why
FR-094 Changes keep the old and new value, who and when
FR-095 Managers and administrators can read the history
FR-096 History can't be changed or deleted
# Business rules
BR-01 A batch is known by supplier, product and code together
BR-02 A repeat delivery or a move never makes a second batch
# Coursework test cases
TC-1 Repeat delivery of a known batch
TC-2 Stock matches its movements
TC-3 Flagging a product issue
TC-4 An order for more than there is
TC-5 Recall report
# Use cases
UC-01.main Manage products and suppliers
UC-01.A1 Missing information
UC-01.A2 Save fails
UC-01.A3 Deleting a used record
UC-01.A4 Duplicate SKU
UC-02.main Receive a batch
UC-02.A1 Missing detail
UC-02.A2 Same identifier with different details
UC-02.A3 Save fails
UC-03.main Manage warehouse stock
UC-03.A1 Unknown batch
UC-03.A2 More than there is
UC-03.A3 Missing reason
UC-03.A4 Transfer difference
UC-03.A5 Adjustment waits for approval
UC-03.A6 Stock in transit
UC-03.A7 Quarantine release
UC-04.main Create an order
UC-04.A1 Nothing in stock
UC-04.A2 Missing details
UC-04.A3 Changing an existing order
UC-04.A4 Draft
UC-04.A5 Partly reserved
UC-04.A6 Reserved for someone else
UC-04.A7 Cancel
UC-04.A8 Reduce
UC-04.A9 Return
UC-05.main Dispatch an order
UC-05.A1 Batch missing or wrong
UC-05.A2 Recalled batch
UC-05.A3 Not enough
UC-05.A4 Which batch goes first
UC-05.A5 Out of date
UC-05.A6 Reserved batch became unusable
UC-05.A7 Part dispatch
UC-05.A8 Shortage
UC-06.main Flag and decide a recall
UC-06.A1 Batch not found
UC-06.A2 Missing reason
UC-06.A3 Block could not be applied
UC-06.A4 Hold failed at a place
UC-06.A5 Missing batch, place or reason
UC-06.A6 Decision by the wrong person
UC-06.A7 Reversal
UC-07.main Trace a batch
UC-07.A1 Batch not found
UC-07.A2 Missing links
UC-08.main Review and export a recall report
UC-08.A1 Missing data
UC-08.A2 Generation fails
UC-08.A3 Save or export fails
UC-08.A4 Incomplete report
UC-08.A5 Export can be retried
UC-08.A6 No report is claimed after a failure
UC-08.A7 Outstanding orders shown apart
UC-09.main Access and history
UC-09.A1 Not signed in
UC-09.A2 Not allowed
UC-09.A3 Customer details protected
UC-09.A4 History can't be written
UC-09.A5 Attempt to change history
# Design use case error flows
T1.E1 Receive: missing field
T1.E2 Receive: bad quantity
T1.E3 Receive: no expiry date
T1.E4 Receive: fewer than expected
T1.E5 Receive: save fails
T2.E1 Order: no stock at the warehouse
T2.E2 Order: incomplete
T2.E3 Order: part of a line available
T2.E4 Order: stock already reserved
T2.E5 Order: saved as draft
T2.E6 Order: cancelled or lowered
T2.E7 Order: deleting something dispatched
T3.E1 Dispatch: order already finished
T3.E2 Dispatch: blocked batch
T3.E3 Dispatch: reserved batch became unusable
T3.E4 Dispatch: shortage
T3.E5 Dispatch: sent twice
T3.E6 Dispatch: save fails part way
T4.E1 Flag: no such batch
T4.E2 Flag: missing place or reason
T4.E3 Flag: hold fails somewhere
T4.E4 Flag: save fails
T5.E1 Trace: no such batch
T5.E2 Trace: never dispatched
T5.E3 Trace: missing links
T5.E4 Trace: customer details hidden
T6.E1 Decide: not allowed
T6.E2 Decide: no reason
T6.E3 Decide: released
T6.E4 Decide: reversed
T6.E5 Decide: save fails
T7.E1 Report: missing data
T7.E2 Report: records changed since
T7.E3 Report: generation fails
T7.E4 Report: export fails and is retried
# Quality targets
NFR-P1 10 people, 100 requests over 30 minutes: 95% under 2 s, none over 5 s
NFR-P2 100 traces both ways: 95% under 5 s, none over 10 s
NFR-P3 15 PDF exports of 100, 250 and 500 lines, each under 10 s
NFR-P4 70 people for 6 hours, under 1% failures
NFR-P5 Every create, read, update and delete screen under 10 s at 10 Mbps, five runs
NFR-S1 40 allocation attempts: every recalled batch refused, every good one accepted
NFR-S2 40 dispatch attempts by repeat click and direct request, stock unchanged
NFR-S3 Every refusal names the batch and its status
NFR-S4 15 recalls: exactly the affected stock, order lines and dispatches, in 5 s
NFR-S5 Deleting only archives, for every role that may
NFR-S6 Only a manager releases quarantine, 5 tries by every other role
NFR-SEC1 The fifth wrong password locks the account for 15 minutes
NFR-SEC2 Signed out after 20 idle minutes
NFR-SEC3 Every refused request is logged
NFR-SEC4 History survives an administrator, three entries at once
NFR-SEC5 Traffic is encrypted
NFR-Q1 Stock matches an independent count after a full run at two warehouses
"""


def statements() -> list[tuple[str, dict]]:
	groups = []
	for line in STATEMENTS.strip().splitlines():
		if line.startswith("# "):
			groups.append((line[2:], {}))
		else:
			key, text = line.split(" ", 1)
			groups[-1][1][key] = text
	return groups


def claims() -> dict[str, list[tuple[str, str]]]:
	"""{ID: [(file, test)]}"""
	found = {}

	def claim(key, file, test):
		if (file, test) not in found.setdefault(key, []):
			found[key].append((file, test))

	for path in sorted([*HERE.glob("test_*.py"), HERE / "load.py", *(APP.parents[1] / "e2e").glob("*.spec.js")]):
		test, scope = "", ""
		for line in path.read_text().splitlines():
			if match := re.match(r"class (\w+)|\s*def (\w+)|\s*test\(\s*[\"'](.+?)[\"']", line):
				test = match[1] or match[2] or match[3]
				scope = test if match[1] else scope
				if not test.startswith("test_") or not match[2]:
					pass
				else:
					for kind, number in re.findall(r"(?:^|_)(fr|nfr_sec|nfr_s|nfr_p|nfr_q|br|pf|s)(\d+)(?=_|$)", test):
						if kind == "fr":
							claim(f"FR-{number}", path.name, test)
						elif kind == "br":
							claim(f"BR-{number}", path.name, test)
						elif kind == "pf":
							claim(f"PF-{int(number)}", path.name, test)
						elif kind == "s" and "nfr_s" in test:
							claim(f"NFR-S{number}", path.name, test)
						elif kind != "s":
							claim(f"NFR-{kind[4:].upper()}{number}", path.name, test)
			if "Covers:" in line:
				for key in re.findall(r"\b(?:FR-\d{3}|BR-\d\d|PF-\d+|TC-\d|UC-\d\d\.(?:main|A\d)|T\d\.E\d|NFR-[A-Z]+\d)\b", line.split("Covers:")[1]):
					claim(key, path.name, test)
	return found


def markdown() -> str:
	found, out, total = claims(), [], 0
	for title, items in statements():
		out += [f"\n## {title}\n", "| ID | What | Proved by |", "|---|---|---|"]
		for key, text in items.items():
			total += 1
			tests = "<br>".join(f"`{file}` {test}" for file, test in found.get(key, [])) or "**nothing yet**"
			out.append(f"| {key} | {text} | {tests} |")
	head = f"""# Requirement coverage

All {total} requirements, use case flows, rules and targets from the Group 17 documents, and the tests that prove each one. This file is generated by `apps/fdirt/fdirt/tests/coverage.py`, and a test fails if any line has no test.

- `UC-04.A5` is alternative flow A5 of use case UC-04 in the requirements document.
- `T2.E3` is error flow E3 of use case table 2 in the design document.
- Measured results are in [docs/measurements.md](docs/measurements.md)."""
	return head + "\n" + "\n".join(out) + "\n"


if __name__ == "__main__":
	print(markdown(), end="")
