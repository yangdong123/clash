#!/usr/bin/env python3
"""Regression checks for Clash-My-Best-Full-optimized.ini.

Run: python3 -m unittest tests/test_clash_my_best_full_optimized.py -v

These assertions encode the failures that were actually reproduced against
subconverter v0.9.0 and mihomo v1.19.13, so a later edit cannot silently
reintroduce them.
"""

from pathlib import Path
import re
import unittest

CONFIG = Path(__file__).resolve().parents[1] / "Clash-My-Best-Full-optimized.ini"

# SubConverter silently discards the whole external config above this count
# (HTTP 200, output reverts to the built-in default template). Verified:
# 64 declarations convert, 65 revert.
MAX_RULESET_DECLARATIONS = 64

# Domains whose group placement must be decidable from inline rules alone,
# i.e. they must still route correctly when every remote list fails to download.
ROUTING_EXPECTATIONS = {
    # grok.com appears in Twitter.list too; AI2 must come first.
    "grok.com": "✨ AI2",
    "x.ai": "✨ AI2",
    "gemini.google.com": "✨ AI2",
    "aistudio.google.com": "✨ AI2",
    "meta.ai": "✨ AI2",
    "perplexity.ai": "✨ AI2",
    "claude.com": "✨ AI2",
    "challenges.cloudflare.com": "✨ AI1",
    # Prime must precede Amazon: the Amazon group defaults to DIRECT and
    # aiv-cdn.net / amazonvideo.com do not work directly from CN.
    "primevideo.com": "🍿 Prime",
    "amazon.com": "🌳 Amazon",
    "max.com": "🎬 HBO",
    "threads.net": "🗣️ Facebook",
    "google.com": "🅶 Google",
    "microsoft.com": "Ⓜ️ Microsoft",
    "apple.com": "🍎 Apple",
    "steamcommunity.com": "🎮 Steam",
    "epicgames.com": "🕹️ Game",
}

# Domains routed by a remote list that must win over a later brand group.
# These can only be asserted by declaration order, not by inline resolution.
PRECEDENCE_CASES = [
    # (group that must come first, group that must come later)
    ("🚌 个人直连", "🎮 Steam"),
    ("🛸 个人代理", "🍎 Apple"),
    ("🛸 个人代理", "🎮 Steam"),
    ("🛸 个人代理", "📘 GitHub"),
]

# Short country codes embedded inside unrelated words: a bare `US`/`AU`/`DE`/`IN`
# must never fire here. These are the shapes that break unanchored regexes.
FALSE_POSITIVE_NAMES = [
    "AUsome 01", "RUseful 01", "USandbox 01", "DEll 01",
    "INdex 01", "COre 01", "NOde 01", "ITems 01",
    "SEcure 01", "CHat 01", "MXene 01", "ATom 01",
]

# Groups whose whole purpose is breadth; a broad match is not a bug there.
BREADTH_GROUPS = {"所有-自动", "所有-手动"}

COUNTRY_CASES = {
    "香港-自动": ["🇭🇰 香港 01", "HK 01", "Hong Kong 01"],
    "台湾-自动": ["🇹🇼 台灣 01", "台湾 01", "Taiwan 01"],
    "日本-自动": ["🇯🇵 日本 01", "JP Tokyo", "Japan 01"],
    "新加坡-自动": ["🇸🇬 新加坡 01", "SG 01", "Singapore 01"],
    "韩国-自动": ["🇰🇷 韩国 01", "KR Seoul", "Korea 01"],
    "美国-自动": ["🇺🇸 美国 01", "US Los Angeles", "United States 01"],
    "欧洲-自动": ["🇩🇪 德国 01", "France Paris", "UK London", "🇨🇭 Switzerland"],
    "美洲-自动": ["🇨🇦 加拿大 01", "Brazil 01", "Mexico 01"],
    "大洋洲-自动": ["🇦🇺 澳大利亚 01", "🇳🇿 新西兰 01", "Australia Sydney"],
    "中东非洲-自动": ["🇦🇪 迪拜", "🇿🇦 南非 01", "Saudi Arabia 01"],
}

PROBE_URL = "http://cp.cloudflare.com/generate_204"
TIMING = "300,5,80"


def read_config():
    return CONFIG.read_text(encoding="utf-8")


def active_lines(text):
    """Non-empty, non-comment lines only."""
    return [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith(";")]


def parse_groups(text):
    """name -> dict(kind, members, regex, url, timing) for active custom_proxy_group lines."""
    groups = {}
    for line in active_lines(text):
        if not line.startswith("custom_proxy_group="):
            continue
        fields = line.removeprefix("custom_proxy_group=").split("`")
        name = fields[0]
        g = {"kind": fields[1], "members": [], "regex": None, "url": None, "timing": None}
        if g["kind"] in ("url-test", "fallback", "load-balance"):
            g["regex"], g["url"], g["timing"] = fields[2], fields[-2], fields[-1]
        else:
            g["members"] = [f[2:] for f in fields[2:] if f.startswith("[]")]
            # `select`.*` / `select`(?i)...` is a regex group, not a member list.
            if fields[2:] and not g["members"]:
                g["regex"] = fields[2]
        groups[name] = g
    return groups


def ruleset_lines(text):
    return [l for l in active_lines(text) if l.startswith("ruleset=")]


def inline_rules(text):
    """(group, rule_text) for every `[]`-prefixed declaration, in file order."""
    out = []
    for line in ruleset_lines(text):
        group, rest = line[len("ruleset="):].split(",", 1)
        if rest.startswith("[]"):
            out.append((group, rest[2:]))
    return out


def resolve_inline(text, domain):
    """First matching inline rule's group, mirroring mihomo's DOMAIN/DOMAIN-SUFFIX/KEYWORD."""
    for group, rule in inline_rules(text):
        parts = [p.strip() for p in rule.split(",")]
        if len(parts) < 2:
            continue
        kind, value = parts[0], parts[1].lower()
        if kind == "DOMAIN" and domain == value:
            return group
        if kind == "DOMAIN-SUFFIX" and (domain == value or domain.endswith("." + value)):
            return group
        if kind == "DOMAIN-KEYWORD" and value in domain:
            return group
    return None


def declaration_index(text, group):
    """Index of the first remote/list declaration for a group, in ruleset order."""
    for i, line in enumerate(ruleset_lines(text)):
        if line.startswith(f"ruleset={group},") and "[]" not in line:
            return i
    return None


class ClashOptimizedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = read_config()
        cls.groups = parse_groups(cls.text)

    def test_ruleset_declarations_within_backend_limit(self):
        """Above 64 declarations subconverter drops the *entire* external config."""
        count = len(ruleset_lines(self.text))
        self.assertLessEqual(
            count, MAX_RULESET_DECLARATIONS,
            f"{count} ruleset declarations; subconverter silently discards the whole "
            f"file above {MAX_RULESET_DECLARATIONS} while still returning HTTP 200",
        )

    def test_all_declarations_are_unique(self):
        lines = ruleset_lines(self.text)
        dupes = {l for l in lines if lines.count(l) > 1}
        self.assertEqual(dupes, set(), f"duplicate ruleset declarations: {sorted(dupes)}")

    def test_group_names_are_unique(self):
        names = [l.split("=", 1)[1].split("`", 1)[0]
                 for l in active_lines(self.text) if l.startswith("custom_proxy_group=")]
        self.assertEqual(len(names), len(set(names)))

    def test_private_ranges_use_lan_not_private(self):
        """GEOIP,private misses with MMDB mode; GEOIP,lan works in both modes."""
        active = [l for l in active_lines(self.text) if l.startswith("ruleset=")]
        self.assertIn("[]GEOIP,lan,no-resolve", active[0])
        self.assertFalse(
            any("GEOIP,private" in l for l in active),
            "GEOIP,private matches nothing in MMDB mode; use GEOIP,lan",
        )

    def test_domestic_geoip_precedes_final_and_final_goes_abroad(self):
        lines = ruleset_lines(self.text)
        geoip_cn = next(i for i, l in enumerate(lines) if l.endswith(",[]GEOIP,CN,no-resolve"))
        final = next(i for i, l in enumerate(lines) if l.endswith(",[]FINAL"))
        self.assertEqual(final, len(lines) - 1, "FINAL must be the last declaration")
        self.assertLess(geoip_cn, final, "GEOIP,CN must precede FINAL")
        self.assertIn("🌍 国外,[]FINAL", self.text)
        self.assertNotIn("国内,[]FINAL", self.text)

    def test_there_is_a_dot_cn_safety_net(self):
        """If China.list fails to download, .cn must still not fall through to the proxy."""
        self.assertIn("[]DOMAIN-SUFFIX,cn", self.text)

    def test_country_regexes_match_expected_names(self):
        for group, names in COUNTRY_CASES.items():
            self.assertIn(group, self.groups, f"missing group {group}")
            pattern = re.compile(self.groups[group]["regex"], re.IGNORECASE)
            for name in names:
                with self.subTest(group=group, name=name):
                    self.assertRegex(name, pattern)

    def test_country_regexes_reject_short_code_false_positives(self):
        """A bare short code must not fire inside an unrelated word (AUsome, DEll, ITems)."""
        for group, g in self.groups.items():
            if group in BREADTH_GROUPS or not g["regex"]:
                continue
            pattern = re.compile(g["regex"], re.IGNORECASE)
            for name in FALSE_POSITIVE_NAMES:
                with self.subTest(group=group, name=name):
                    hit = pattern.search(name)
                    detail = hit.group(0) if hit else ""
                    self.assertFalse(hit, f"{group} falsely matched {name!r} on {detail!r}")

    def test_country_regexes_do_not_shadow_other_countries(self):
        """Country groups must stay mutually exclusive on the names they own."""
        groups = {k: re.compile(v["regex"], re.IGNORECASE)
                  for k, v in self.groups.items()
                  if k not in BREADTH_GROUPS and v["regex"] and k.endswith("-自动")}
        for name, owners in COUNTRY_CASES.items():
            for probe in owners:
                hits = [g for g, pat in groups.items() if pat.search(probe)]
                with self.subTest(probe=probe):
                    self.assertIn(name, hits, f"{probe!r} not matched by {name}")

    def test_all_url_test_groups_share_probe_and_timing(self):
        auto = [g for g in self.groups.values() if g["kind"] == "url-test"]
        self.assertGreaterEqual(len(auto), 10)
        for g in auto:
            self.assertEqual(g["url"], PROBE_URL)
            self.assertEqual(g["timing"], TIMING)

    def test_every_referenced_group_is_defined(self):
        defined = set(self.groups) | {"DIRECT", "REJECT"}
        for name, g in self.groups.items():
            for member in g["members"]:
                with self.subTest(group=name, member=member):
                    self.assertIn(member, defined)

    def test_region_selector_does_not_duplicate_global_auto(self):
        members = self.groups["🌎 地区选择"]["members"]
        self.assertEqual(len(members), len(set(members)))
        self.assertNotIn("其他-自动", members, "url-test .* already equals 所有-自动")

    def test_no_nested_proxy_urls(self):
        self.assertNotIn("gh-proxy.com/http", self.text)

    def test_ad_nodes_are_excluded(self):
        # Verified: the INI key is exclude_remarks; plain `exclude` is ignored.
        self.assertRegex(self.text, r"(?m)^exclude_remarks=")

    def test_critical_domains_have_inline_rules_before_final(self):
        """Every routing expectation must be decidable without any remote list."""
        for domain, expected in ROUTING_EXPECTATIONS.items():
            with self.subTest(domain=domain):
                actual = resolve_inline(self.text, domain)
                self.assertEqual(actual, expected,
                                 f"{domain} resolves to {actual!r} inline, expected {expected!r}")

    def test_personal_lists_precede_brand_groups(self):
        """Personal exceptions must be matched before the brand groups they override."""
        for first, later in PRECEDENCE_CASES:
            with self.subTest(first=first, later=later):
                i = declaration_index(self.text, first)
                j = declaration_index(self.text, later)
                self.assertIsNotNone(i, f"no remote declaration for {first}")
                self.assertIsNotNone(j, f"no remote declaration for {later}")
                self.assertLess(i, j, f"{first} must be declared before {later}")

    def test_group_names_have_no_repeated_joiners(self):
        """Emoji labels must be byte-identical between ruleset= and custom_proxy_group=."""
        bad = re.findall(r"👯[\u200d]{2,}♂️", self.text)
        self.assertEqual(
            bad, [],
            "TikTok label has repeated zero-width joiners: ruleset= and "
            "custom_proxy_group= then disagree and mihomo reports 'proxy not found'",
        )

    def test_every_ruleset_group_has_a_definition(self):
        """A typo'd label makes generated YAML reference a group that does not exist."""
        declared = {
            line.split("=", 1)[1].split(",", 1)[0]
            for line in ruleset_lines(self.text)
        }
        missing = sorted(declared - set(self.groups))
        self.assertEqual(missing, [], f"ruleset groups with no custom_proxy_group: {missing}")

    def test_prime_precedes_amazon(self):
        """Amazon defaults to DIRECT; Prime Video does not work directly from CN."""
        lines = ruleset_lines(self.text)
        prime = next(i for i, l in enumerate(lines) if l.startswith("ruleset=🍿 Prime,"))
        amazon = next(i for i, l in enumerate(lines) if l.startswith("ruleset=🌳 Amazon,"))
        self.assertLess(prime, amazon)

    def test_youtube_precedes_google(self):
        """YouTube.list carries DOMAIN-KEYWORD,youtube; Google.list has DOMAIN-KEYWORD,google."""
        lines = ruleset_lines(self.text)
        yt = next(i for i, l in enumerate(lines) if l.startswith("ruleset=🎞️ YouTube,"))
        goog = next(i for i, l in enumerate(lines) if l.startswith("ruleset=🅶 Google,"))
        self.assertLess(yt, goog)

    def test_ai_precedes_social_and_google(self):
        lines = ruleset_lines(self.text)
        ai2 = next(i for i, l in enumerate(lines) if l.startswith("ruleset=✨ AI2,"))
        tw = next(i for i, l in enumerate(lines) if l.startswith("ruleset=🕊️ Twitter(X),"))
        goog = next(i for i, l in enumerate(lines) if l.startswith("ruleset=🅶 Google,"))
        self.assertLess(ai2, tw)
        self.assertLess(ai2, goog)

    def test_generator_flags_enabled(self):
        self.assertIn("enable_rule_generator=true", self.text)
        self.assertIn("overwrite_original_rules=true", self.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)