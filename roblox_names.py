"""Roblox username generator + availability checker.

Examples:
  python roblox_names.py --length 4 --underscore          # find 5 free 4-char names
  python roblox_names.py --pattern CVCV --count 10        # pronounceable, e.g. "bako"
  python roblox_names.py --pattern LLLD --prefix x         # e.g. "xabc1"
  python roblox_names.py --check Builderman cool_dude      # check specific names
  python roblox_names.py --length 5 --out free.txt         # also append hits to a file

Pattern letters: C consonant, V vowel, L letter, D digit, ? any letter/digit,
W a short word, O a word from the bigger one-word list, _ underscore; anything else is kept literally.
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
# bigger pool for "One word" names: real words, many uncommon so some are still free
ONE_WORDS = sorted(set(WORDS + """
abyss acorn adder aegis agate alder algae alloy almond amber amulet anchor anvil apex apricot
arbor arcade archer ardent argon aria armor arrow aspen aster astral atlas atom aura aurora autumn
avalon azure badger bamboo bandit banjo banner baron basalt basil bayou beacon bear beetle bellow
beryl birch bison bistro blade blight blink bliss blitz bloom blossom blurb bogey bongo bonsai
boulder bounty bramble brass bravo breeze briar brine bristle brook bruin buckle bugle bunker
burrow buzzard cactus cadet cairn calico cameo camphor canary candle canyon caper caramel cargo
carmine carnage carrot cascade cashew castle cedar cello cellar cinder cipher citrus clover cobalt
cocoa comet condor copper corsair cosmic cougar coyote crater crescent cricket crimson crocus
crown crystal cumin cypress dagger dahlia daisy dapper datum decoy delta denim dervish desert
dingo dirge ditto domino dragon drake dryad dune dynamo eagle eclipse eddy elder elixir elm
emerald empire enigma epoch equinox ermine falcon fable fathom feather fennel ferret fiesta fig
finch fjord flint flora fondue forge fossil fresco frigate fudge fungi gadget galaxy gambit gamma
gargoyle garnet gazelle gecko geyser ginger glacier glade glimmer gnome goblin gopher gorge
granite graphite gravel griffin grizzly grotto guava halo hammer harbor harp harvest hazel
heron hickory hollow horizon hornet husky hydra hyena icicle igloo indigo inferno iris islet
jackal jaguar jasper javelin jester jigsaw jolly jubilee juniper jupiter karma kayak kelp kernel
kestrel kettle kiwi koala kraken lagoon lancer lantern larch lark laser latte laurel legend lemon
lemur lichen lilac linen locket locust lodge lucid lumen lunar lupine lyric macaw magma magnet
mallow mammoth mantis marble marlin marsh marvel mason meadow medley melon mercury merlin meteor
mimic minnow mirage mocha mohawk molten monarch monsoon moose mosaic mozzie muffin mural musket
mustang nacho narwhal nebula nectar needle nimbus nomad nutmeg oasis obsidian ocelot octane olive
onion opal oracle orbit orchid osprey otter outlaw oyster paddle pagoda paladin panda panther
papaya paprika parrot pastel patrol pebble pecan pelican pepper petal phantom phoenix pickle
pilgrim pinecone piper pirate pistachio plasma polar pollen poncho poppy porter potion prairie
prism prowl puffin pumpkin python quartz quasar quill quiver radar radish raptor ravine reef
relic remedy ripple river rocket rodeo rover rumble saber saffron salmon sapphire satin saturn
scarab scarlet scout sentinel sepia sequoia serpent shadow shamrock sherpa shogun sierra signal
sketch sloth smoky solar sonnet sorbet sparrow specter sphinx spice spider spruce squall squid
stallion stardust stealth stingray stone stork summit sundae sunset tamarind tango tapir tempest
temple tenor thistle thorn thunder thyme timber titan topaz torch tornado totem toucan trident
trinket trout truffle tulip tundra turbo turret tusker twilight typhoon umber unicorn valor
vandal vanilla vapor velvet venom vertex vesper vigil vine violet vortex vulture waffle walnut
walrus warden wasp whisker willow wisp wizard wombat yarrow yonder yukon zebra zenith zephyr zinc
zircon zodiac""".split()))
CHARSETS = {"letters": string.ascii_lowercase, "digits": string.digits,
            "alnum": string.ascii_lowercase + string.digits}


def locally_valid(name):
    """Roblox rules: 3-20 chars, a-z/0-9/_, at most one _, not at start or end."""
    return (bool(re.fullmatch(r"[A-Za-z0-9_]{3,20}", name))
            and name.count("_") <= 1
            and not name.startswith("_") and not name.endswith("_"))


def from_pattern(pattern, caps=False):
    def part(c):
        if c in "WO":  # O = a word from the bigger one-word pool
            word = random.choice(WORDS if c == "W" else ONE_WORDS)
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
