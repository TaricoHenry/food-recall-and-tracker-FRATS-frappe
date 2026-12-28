"""Account lockout (NFR-SEC1): five wrong passwords in a row lock that account for 15 minutes.

Frappe counts the 15 minutes from the first wrong password, so a slow guesser is barely locked at
all. Here they count from the fifth. Frappe also applies the same limit to a network address, which
would lock a whole office after one person's five typos, so an address gets a much higher limit.
"""

from ipaddress import ip_address

from frappe import auth
from frappe.utils import get_datetime

ADDRESS_LIMIT = 100


class AccountLock(auth.LoginAttemptTracker):
	def __init__(self, key, max_consecutive_login_attempts=3, lock_interval=300, **kwargs):
		if _is_address(key):
			max_consecutive_login_attempts = ADDRESS_LIMIT
		super().__init__(key, max_consecutive_login_attempts, lock_interval, **kwargs)

	def add_failure_attempt(self):
		count = self.login_failed_count or 0
		if count > self.max_failed_logins:
			count = 0  # the earlier lock has run out, or we would not have got this far
		self.login_failed_count = count + 1
		self.login_failed_time = get_datetime()


def _is_address(key) -> bool:
	try:
		ip_address(key or "")
	except ValueError:
		return False
	return True


def install():
	auth.LoginAttemptTracker = AccountLock
