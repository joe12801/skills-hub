#!/usr/bin/env python3
"""Generate a random Muse signup identity (birthday, name, password, email local-part).

Usage: python gen_identity.py
Output: one-line JSON on stdout.
"""
import datetime
import json
import secrets
import string

FIRST_NAMES = [
    "Ethan", "Olivia", "Liam", "Emma", "Noah", "Ava", "Mason", "Sophia",
    "Lucas", "Mia", "Logan", "Isabella", "Elijah", "Amelia", "James", "Harper",
    "Benjamin", "Evelyn", "Henry", "Abigail", "Alexander", "Emily", "Daniel",
    "Ella", "Michael", "Scarlett", "Jackson", "Grace", "Sebastian", "Chloe",
    "Jack", "Zoey", "Owen", "Nora", "Samuel", "Lily", "Ryan", "Hannah",
]
LAST_NAMES = [
    "Carter", "Bennett", "Parker", "Mitchell", "Reed", "Brooks", "Hayes", "Ward",
    "Cooper", "Foster", "Morgan", "Bailey", "Sullivan", "Price", "Watson", "Sanders",
    "Barnes", "Ross", "Fisher", "Henderson", "Coleman", "Simmons", "Jordan", "Reynolds",
    "Patterson", "Hamilton", "Graham", "Wallace", "West", "Cole", "Stone", "Knight",
    "Harrison", "Fleming", "Spencer", "Chambers", "Lawson", "Tucker", "Morris", "Dunn",
]


def random_birthday():
    """Return a date for age 20..39 (always adult, never near the 18 boundary)."""
    age = secrets.randbelow(20) + 20
    today = datetime.date.today()
    year = today.year - age
    month = secrets.randbelow(12) + 1
    day = secrets.randbelow(28) + 1  # 1..28 is valid in every month
    d = datetime.date(year, month, day)
    # If birthday hasn't happened yet this year, real age is age-1; still >= 19.
    return d, age


def random_password(length=16):
    lower = string.ascii_lowercase
    upper = string.ascii_uppercase
    digits = string.digits
    symbols = "!@#%^*-_"
    pools = [lower, upper, digits, symbols]
    chars = [secrets.choice(p) for p in pools]
    allchars = lower + upper + digits + symbols
    chars += [secrets.choice(allchars) for _ in range(length - len(chars))]
    # Fisher-Yates shuffle with secrets
    for i in range(len(chars) - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        chars[i], chars[j] = chars[j], chars[i]
    return "".join(chars)


def random_local_part(n=10):
    alphabet = string.ascii_lowercase + string.digits
    first = secrets.choice(string.ascii_lowercase)
    return first + "".join(secrets.choice(alphabet) for _ in range(n - 1))


def main():
    d, age = random_birthday()
    ident = {
        "email_local": random_local_part(),
        "birthday": d.isoformat(),
        "age": age,
        "first_name": secrets.choice(FIRST_NAMES),
        "last_name": secrets.choice(LAST_NAMES),
        "password": random_password(),
    }
    print(json.dumps(ident, ensure_ascii=False))


if __name__ == "__main__":
    main()
