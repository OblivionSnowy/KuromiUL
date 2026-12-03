"""Roblox username generator + availability checker.

Examples:
  python roblox_names.py --length 4 --underscore          # find 5 free 4-char names
  python roblox_names.py --pattern CVCV --count 10        # pronounceable, e.g. "bako"
  python roblox_names.py --pattern LLLD --prefix x         # e.g. "xabc1"
  python roblox_names.py --check Builderman cool_dude      # check specific names
  python roblox_names.py --length 5 --out free.txt         # also append hits to a file

Pattern letters: C consonant, V vowel, L letter, D digit, ? any letter/digit,
W a short word, _ underscore; anything else is kept literally.
"""
import argparse
import json
import random
import re
import string
import sys
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError

API = "https://auth.roblox.com/v1/usernames/validate"
VOWELS = "aeiou"
CONSONANTS = "bcdfghjklmnprstvwxyz"
POOLS = {
    "C": CONSONANTS,
    "V": VOWELS,
    "L": string.ascii_lowercase,
    "D": string.digits,
    "?": string.ascii_lowercase + string.digits,
}
WORDS = """ace arc ash axe bat bay bee blaze blox bolt boba byte cat chef clay cloud coal cobra
coco comet cookie coral cosmo crow crypt cube cyber dash dawn deer dex dino dove drift dusk echo
edge elf ember fang fern fire fizz flame flare flux fox frog frost fury gale gem ghost glitch glow
gold golem grim gust hawk haze hero hex honey ice ink ion iron ivy jade jam jet kai kilo king kite
koi lava leaf lime lion lotus lux lynx mage mango maple mint mist moon moss moth myth neo neon ninja
nova oak omen onyx orb orca owl peach pearl pixel plum pog pulse puma quake quest rain rave raven
rex rift robo rogue rose ruby rune rush sage salt shade shark silk sky slate slime snow sol sonic
spark star steel storm sun swift taco tide tiger toast toxic tusk vex viper void volt wave wild
wing wolf wren yeti zap zen zero zest""".split()
CHARSETS = {"letters": string.ascii_lowercase, "digits": string.digits,
            "alnum": string.ascii_lowercase + string.digits}


def locally_valid(name):
    """Roblox rules: 3-20 chars, a-z/0-9/_, at most one _, not at start or end."""
    return (bool(re.fullmatch(r"[A-Za-z0-9_]{3,20}", name))
            and name.count("_") <= 1
            and not name.startswith("_") and not name.endswith("_"))


def from_pattern(pattern, caps=False):
    def part(c):
        if c == "W":
            word = random.choice(WORDS)
            return word.capitalize() if caps else word
        return random.choice(POOLS[c]) if c in POOLS else c
    return "".join(part(c) for c in pattern)


def random_name(length, chars, underscore):
    name = [random.choice(chars) for _ in range(length)]
    if underscore and length >= 3:
        name[random.randint(1, length - 2)] = "_"
    return "".join(name)


def check(name, delay):
    """Returns (code, message). code 0 = available."""
    url = API + "?" + urllib.parse.urlencode(
        {"request.username": name, "request.birthday": "2000-01-01"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                data = json.load(r)
            return data.get("code"), data.get("message", "")
        except HTTPError as e:
            if e.code == 429:  # rate limited: back off and retry
                wait = delay * 2 ** (attempt + 2)
                print(f"  rate limited, waiting {wait:.0f}s...", file=sys.stderr)
                time.sleep(wait)
                continue
            return None, f"HTTP {e.code}"
        except OSError as e:
            return None, str(e)
    return None, "gave up after repeated rate limits"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--check", nargs="+", metavar="NAME", help="check these names and exit")
    p.add_argument("--length", type=int, default=4, help="name length (ignored with --pattern)")
    p.add_argument("--chars", choices=CHARSETS, default="alnum")
    p.add_argument("--underscore", action="store_true", help="put one _ inside each name")
    p.add_argument("--pattern", help="e.g. CVCV, LLDD, C_VC")
    p.add_argument("--prefix", default="")
    p.add_argument("--suffix", default="")
    p.add_argument("--count", type=int, default=5, help="how many free names to find")
    p.add_argument("--max-tries", type=int, default=300)
    p.add_argument("--delay", type=float, default=0.6, help="seconds between requests")
    p.add_argument("--out", help="append free names to this file")
    p.add_argument("--verbose", "-v", action="store_true", help="show taken names too")
    a = p.parse_args()

    if a.check:
        for name in a.check:
            if not locally_valid(name):
                print(f"INVALID  {name}  (breaks Roblox name rules)")
                continue
            code, msg = check(name, a.delay)
            print(f"{'FREE' if code == 0 else 'NO':8} {name}  {msg}")
            time.sleep(a.delay)
        return

    tried, found = set(), []
    while len(found) < a.count and len(tried) < a.max_tries:
        core = from_pattern(a.pattern) if a.pattern else random_name(a.length, CHARSETS[a.chars], a.underscore)
        name = a.prefix + core + a.suffix
        if name.lower() in tried or not locally_valid(name):
            tried.add(name.lower())
            continue
        tried.add(name.lower())
        code, msg = check(name, a.delay)
        if code == 0:
            found.append(name)
            print(f"FREE  {name}")
            if a.out:
                with open(a.out, "a") as f:
                    f.write(name + "\n")
        elif a.verbose:
            print(f"no    {name}  {msg}")
        time.sleep(a.delay)

    print(f"\n{len(found)} free / {len(tried)} tried")
    if len(found) < a.count:
        print("Tip: short names are mostly taken. Try --underscore, a longer --length, or a --pattern.")


if __name__ == "__main__":
    main()
