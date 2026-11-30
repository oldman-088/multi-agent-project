"""Tri-locale coverage, RTL correctness and accessibility conformance tests.

Scope
-----
This suite is the Python half of the ``docs/SPEC.md`` §8.2 / §9 quality gates for
internationalisation and accessibility. It verifies, without a browser and
without Node, that the repository really contains everything the specification
demands:

* **Translation coverage** (§8.2 — *"A test fails if any translation key is
  missing in any locale"*): the ``ar``/``en``/``fa`` catalogues are present,
  they define the exact same key set, no value is empty, placeholders match,
  the TypeScript dictionary and the JSON catalogues are in parity, and every
  key the UI asks for exists in all three languages.
* **RTL correctness** (§8.2): Arabic and Persian are RTL, English is LTR,
  Arabic is the default, ``<html lang>``/``<html dir>`` follow the active
  language, the layout uses logical properties only (never ``left``/``right``),
  Latin islands (``dir="ltr"``) wrap code and identifiers, and any arrow-key
  navigation or directional glyph that appears is direction-aware.
* **Accessibility** (§8.2 — skip-to-content link, visible focus rings, full
  keyboard operation, ARIA roles on custom controls, focus-trapped dialogs that
  close on Escape, ``aria-live`` toasts, WCAG AA contrast in every theme and
  axe checks in Playwright): each requirement is asserted against the real
  sources of ``frontend/src/`` and against the committed artefacts.

The suite reads repository files only: it never imports the backend, never
starts a service, never touches the network and never modifies the frontend.
It therefore runs in the CI ``check`` job next to the other Python suites.

Running
-------
``pytest tests/test_i18n_accessibility.py -q``

Gaps that need a browser (the rendered contrast, the real axe scan, the
geometric RTL mirroring) are covered by the TypeScript and Playwright suites
(``frontend/src/__tests__/accessibility.test.tsx`` and ``tests/a11y/``); this
suite proves that those gates exist, are wired into CI, and that the artefacts
they depend on are committed.
"""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path

import pytest

# --------------------------------------------------------------------------- #
# Paths and constants
# --------------------------------------------------------------------------- #
REPO_ROOT = Path(__file__).resolve().parents[1]

FRONTEND_SRC = REPO_ROOT / "frontend" / "src"
FRONTEND_I18N = FRONTEND_SRC / "i18n"
FRONTEND_TRANSLATIONS = FRONTEND_I18N / "translations.ts"
FRONTEND_CONTEXT = FRONTEND_I18N / "context.tsx"
FRONTEND_APP = FRONTEND_SRC / "App.tsx"
FRONTEND_STYLES = FRONTEND_SRC / "styles.css"

APPS_WEB_I18N = REPO_ROOT / "apps" / "web" / "src" / "i18n"
APPS_WEB_DIRECTION = APPS_WEB_I18N / "direction.ts"
APPS_WEB_LOCALES = APPS_WEB_I18N / "locales"

A11Y_TESTS = REPO_ROOT / "tests" / "a11y"
SCREENSHOT_ROOT = REPO_ROOT / "docs" / "screenshots" / "a11y"
UI_GUIDE = REPO_ROOT / "docs" / "UI_GUIDE.md"
SPEC_PATH = REPO_ROOT / "docs" / "SPEC.md"
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check.sh"
I18N_GATE = REPO_ROOT / "scripts" / "check-i18n.mjs"
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
PACKAGE_JSON = REPO_ROOT / "package.json"

LOCALES = ("ar", "en", "fa")
REFERENCE_LOCALE = "en"
DEFAULT_LOCALE = "ar"
EXPECTED_DIRECTION = {"ar": "rtl", "en": "ltr", "fa": "rtl"}
STORAGE_KEY = "i18nextLng"

WCAG_AA_MIN_RATIO = 4.5
SCREENSHOT_WIDTH = 1280
SCREENSHOT_HEIGHT = 800

#: The exact accessibility requirements of ``docs/SPEC.md`` §8.2 that this
#: suite enforces, quoted from the specification.
SPEC_ACCESSIBILITY_REQUIREMENTS = (
    "skip-to-content link",
    "visible focus rings",
    "full keyboard operation",
    "ARIA roles on all custom controls",
    "focus-trapped dialogs that close on Escape",
    "aria-live",
    "WCAG AA contrast in every theme",
    "axe checks in Playwright",
)

_REQUIRED_SOURCES = (
    FRONTEND_APP,
    FRONTEND_STYLES,
    FRONTEND_TRANSLATIONS,
    FRONTEND_CONTEXT,
    APPS_WEB_DIRECTION,
    APPS_WEB_LOCALES / "en.json",
    A11Y_TESTS / "pages.a11y.spec.ts",
)

_missing_sources = [path for path in _REQUIRED_SOURCES if not path.exists()]
if _missing_sources:  # pragma: no cover - environment guard
    pytest.skip(
        "The tri-locale frontend sources are not present in this checkout ("
        + ", ".join(str(path.relative_to(REPO_ROOT)) for path in _missing_sources)
        + "); the i18n/RTL/accessibility conformance suite cannot run. Recorded "
        "skip, never a silent pass (docs/SPEC.md §9).",
        allow_module_level=True,
    )


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _relative(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:  # pragma: no cover - defensive
        return str(path)


def _catalogue(locale: str) -> dict[str, str]:
    """Return the JSON catalogue of ``locale`` (``apps/web/src/i18n/locales``)."""
    path = APPS_WEB_LOCALES / f"{locale}.json"
    assert path.exists(), f"missing translation catalogue: {_relative(path)}"
    data = json.loads(_read(path))
    assert isinstance(data, dict), f"{_relative(path)} must contain a JSON object"
    return data


_TS_LOCALE_BLOCK = re.compile(r"^\s{2}(ar|en|fa):\s*\{(.*?)^\s{2}\},", re.MULTILINE | re.DOTALL)
_TS_ENTRY = re.compile(r"^\s*([A-Za-z0-9_]+):\s*'((?:\\'|[^'])*)',?\s*$", re.MULTILINE)


def _frontend_dictionary() -> dict[str, dict[str, str]]:
    """Parse the TypeScript dictionary of ``frontend/src/i18n/translations.ts``."""
    source = _read(FRONTEND_TRANSLATIONS)
    catalogue: dict[str, dict[str, str]] = {}
    for block in _TS_LOCALE_BLOCK.finditer(source):
        locale = block.group(1)
        entries = {
            entry.group(1): entry.group(2).replace("\\'", "'")
            for entry in _TS_ENTRY.finditer(block.group(2))
        }
        catalogue[locale] = entries
    return catalogue


def _placeholders(template: str) -> set[str]:
    """Return the interpolation tokens of a translation template."""
    tokens = {match.group(1) for match in re.finditer(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}", template)}
    tokens |= {
        match.group(1)
        for match in re.finditer(r"(?<!\{)\{\s*([A-Za-z0-9_.-]+)\s*\}(?!\})", template)
    }
    return tokens


def _component_sources() -> dict[Path, str]:
    """Return every non-test frontend source file and its content."""
    sources: dict[Path, str] = {}
    for pattern in ("*.ts", "*.tsx", "*.css"):
        for path in sorted(FRONTEND_SRC.rglob(pattern)):
            if "__tests__" in path.parts or path.name.endswith(".test.ts"):
                continue
            sources[path] = _read(path)
    return sources


def _css_tokens(css: str, selector: str) -> dict[str, str]:
    """Return the ``--nx-*`` design tokens declared in a stylesheet block."""
    start = css.find(f"{selector} {{")
    assert start != -1, f"token block {selector!r} is missing from the stylesheet"
    open_brace = css.index("{", start)
    close_brace = css.index("\n}", open_brace)
    body = css[open_brace + 1 : close_brace]
    return {
        match.group(1): match.group(2).strip()
        for match in re.finditer(r"--nx-([a-z0-9-]+):\s*([^;]+);", body)
    }


def _relative_luminance(hex_color: str) -> float:
    value = hex_color.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(char * 2 for char in value)
    channels = [int(value[index : index + 2], 16) / 255 for index in (0, 2, 4)]

    def linearize(channel: float) -> float:
        if channel <= 0.03928:
            return channel / 12.92
        return ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = (linearize(channel) for channel in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast_ratio(foreground: str, background: str) -> float:
    """WCAG 2.x contrast ratio between two hex colours."""
    first = _relative_luminance(foreground)
    second = _relative_luminance(background)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def _png_size(path: Path) -> tuple[int, int] | None:
    """Return the ``(width, height)`` of a PNG file, or ``None`` when invalid."""
    data = path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    if data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _main_page_slugs() -> list[str]:
    """Return the slugs of the main pages declared by the Playwright suite."""
    pages = _read(A11Y_TESTS / "support" / "pages.ts")
    block = re.search(r"export const MAIN_PAGES[^=]*=\s*\[(.*?)\]\s*as const", pages, re.DOTALL)
    assert block, "tests/a11y/support/pages.ts must declare the MAIN_PAGES inventory"
    slugs = re.findall(r"slug:\s*'([^']+)'", block.group(1))
    assert slugs, "the MAIN_PAGES inventory must not be empty"
    return slugs


def _declared_screenshot_targets() -> set[tuple[str, str]]:
    """Return the ``(locale, page-slug)`` pairs the Playwright suite captures.

    The baseline set lives in one place — ``tests/a11y/support/snapshots.ts`` —
    and is read here the same way the dependency-free CI checker
    (``tests/ci/check-a11y-snapshots.mjs``) reads it: the ``MAIN_PAGES.map(...)``
    spreads (every page in that locale) plus the explicit ``baselineFor(...)``
    entries. That keeps the Python gate, the Node gate and the browser suite on
    a single declaration of which screenshots must be committed.
    """
    snapshots = _read(A11Y_TESTS / "support" / "snapshots.ts")
    slugs = _main_page_slugs()

    targets: set[tuple[str, str]] = set()
    mapped = re.search(r"export const SCREENSHOT_BASELINES[\s\S]*?\n\];", snapshots)
    assert mapped, "tests/a11y/support/snapshots.ts must declare SCREENSHOT_BASELINES"
    block = mapped.group(0)

    for locale in re.findall(
        r"\.\.\.MAIN_PAGES\.map\(\(destination\)\s*=>\s*baselineFor\('([a-z]{2})'",
        block,
    ):
        targets |= {(locale, slug) for slug in slugs}

    explicit = re.findall(
        r"baselineFor\('([a-z]{2})',\s*MAIN_PAGES\.find\(\(page\) => page\.slug === '([^']+)'\)!",
        block,
    )
    targets |= {(locale, slug) for locale, slug in explicit}
    return targets


# --------------------------------------------------------------------------- #
# Translation coverage (SPEC §8.2, §9)
# --------------------------------------------------------------------------- #
class TestTranslationCoverage:
    """The three languages must stay complete and in parity with each other."""

    def test_locale_catalogues_exist_and_are_flat_string_maps(self) -> None:
        for locale in LOCALES:
            catalogue = _catalogue(locale)
            assert catalogue, f"the {locale} catalogue must not be empty"
            for key, value in catalogue.items():
                assert isinstance(key, str) and key.strip(), f"{locale}: invalid key {key!r}"
                assert isinstance(value, str), f"{locale}.{key} must be a string"

    def test_the_three_locales_define_the_exact_same_keys(self) -> None:
        catalogues = {locale: _catalogue(locale) for locale in LOCALES}
        reference = set(catalogues[REFERENCE_LOCALE])
        assert reference, "the reference catalogue must not be empty"

        for locale in LOCALES:
            keys = set(catalogues[locale])
            missing = sorted(reference - keys)
            extra = sorted(keys - reference)
            assert not missing, f"missing translation keys in {locale}: {missing}"
            assert not extra, f"extra translation keys in {locale}: {extra}"

    def test_no_translation_value_is_empty_or_whitespace_only(self) -> None:
        for locale in LOCALES:
            for key, value in _catalogue(locale).items():
                assert value.strip(), f"{locale}.{key} must not be empty"

    def test_placeholder_tokens_are_identical_across_locales(self) -> None:
        catalogues = {locale: _catalogue(locale) for locale in LOCALES}
        for key, reference_value in catalogues[REFERENCE_LOCALE].items():
            expected = _placeholders(reference_value)
            for locale in LOCALES:
                if locale == REFERENCE_LOCALE:
                    continue
                value = catalogues[locale].get(key)
                if value is None:
                    # The missing key itself is reported by the parity test.
                    continue
                actual = _placeholders(value)
                assert actual == expected, (
                    f"placeholder mismatch for {key!r} in {locale}: "
                    f"expected {sorted(expected)}, got {sorted(actual)}"
                )

    def test_frontend_dictionary_is_in_parity_with_the_json_catalogues(self) -> None:
        dictionary = _frontend_dictionary()
        assert set(dictionary) == set(LOCALES), (
            f"the frontend dictionary must define {LOCALES}, got {sorted(dictionary)}"
        )

        catalogues = {locale: _catalogue(locale) for locale in LOCALES}
        for locale in LOCALES:
            frontend_keys = set(dictionary[locale])
            json_keys = set(catalogues[locale])
            assert frontend_keys == json_keys, (
                f"key drift between frontend/src/i18n/translations.ts and "
                f"apps/web/src/i18n/locales/{locale}.json: "
                f"only in TypeScript {sorted(frontend_keys - json_keys)}, "
                f"only in JSON {sorted(json_keys - frontend_keys)}"
            )
            for key in sorted(json_keys):
                assert dictionary[locale][key] == catalogues[locale][key], (
                    f"value drift for {key!r} in {locale} between the TypeScript "
                    "dictionary and the JSON catalogue"
                )

    def test_every_translation_key_used_by_the_ui_exists_in_all_three_catalogues(self) -> None:
        used: set[str] = set()
        for path, source in _component_sources().items():
            if path.suffix not in {".ts", ".tsx"}:
                continue
            used |= set(re.findall(r"\bt\(\s*'([A-Za-z0-9_]+)'", source))
            used |= set(re.findall(r"\bt\(\s*\"([A-Za-z0-9_]+)\"", source))
            # Keys referenced through a typed alias (e.g. `labelKey: 'shortcutPalette'`).
            used |= set(re.findall(r"labelKey:\s*'([A-Za-z0-9_]+)'", source))

        assert used, "no translation key usage was detected in the frontend"
        for locale in LOCALES:
            keys = set(_catalogue(locale))
            missing = sorted(used - keys)
            assert not missing, f"the UI uses keys that are missing in {locale}: {missing}"

    def test_translation_key_type_is_derived_from_the_reference_locale(self) -> None:
        source = _read(FRONTEND_TRANSLATIONS)
        assert "export type TranslationKey = keyof typeof TRANSLATIONS.en;" in source, (
            "TranslationKey must be derived from the reference locale so a missing "
            "key is a compile error"
        )

    def test_arabic_is_the_default_locale_and_the_storage_key_is_shared(self) -> None:
        direction_source = _read(APPS_WEB_DIRECTION)
        assert re.search(r"DEFAULT_LOCALE:\s*SupportedLocale\s*=\s*'ar'", direction_source), (
            "Arabic must be the default locale (SPEC §8.2)"
        )
        assert re.search(r"LOCALE_STORAGE_KEY\s*=\s*'i18nextLng'", direction_source), (
            "the locale storage key must stay 'i18nextLng' in apps/web/src/i18n"
        )

        context_source = _read(FRONTEND_CONTEXT)
        assert "localStorage.getItem('i18nextLng')" in context_source, (
            "frontend/src/i18n/context.tsx must read the locale from 'i18nextLng'"
        )
        assert re.search(r"return\s+'ar';", context_source), (
            "frontend/src/i18n/context.tsx must fall back to Arabic"
        )

    def test_the_missing_key_gate_runs_in_ci(self) -> None:
        """SPEC §8.2: *"A test fails if any translation key is missing in any locale"*."""
        assert I18N_GATE.exists(), f"missing translation gate: {_relative(I18N_GATE)}"
        gate_source = _read(I18N_GATE)
        for locale in LOCALES:
            assert f"'{locale}'" in gate_source, f"the i18n gate must cover {locale}"

        package = json.loads(_read(PACKAGE_JSON))
        assert "i18n:check" in package["scripts"], "package.json must expose the i18n gate"

        workflow = _read(CI_WORKFLOW)
        assert "npm run i18n:check" in workflow, (
            "the CI workflow must run the missing-key check for ar, en and fa"
        )


# --------------------------------------------------------------------------- #
# RTL correctness (SPEC §8.2)
# --------------------------------------------------------------------------- #
class TestRightToLeftCorrectness:
    """Arabic and Persian are RTL, English is LTR, and the layout mirrors."""

    def test_locale_direction_tables_map_ar_en_fa_correctly(self) -> None:
        direction_source = _read(APPS_WEB_DIRECTION)
        table = re.search(r"LOCALE_DIRECTION[^=]*=\s*\{(.*?)\}", direction_source, re.DOTALL)
        assert table, "apps/web/src/i18n/direction.ts must declare LOCALE_DIRECTION"
        parsed = {
            locale: direction
            for locale, direction in re.findall(r"(\w+):\s*'(rtl|ltr)'", table.group(1))
        }
        assert parsed == EXPECTED_DIRECTION, (
            f"the direction table must be {EXPECTED_DIRECTION}, got {parsed}"
        )

        translations_source = _read(FRONTEND_TRANSLATIONS)
        legacy = re.search(r"LOCALE_DIR[^=]*=\s*\{(.*?)\}", translations_source, re.DOTALL)
        assert legacy, "frontend/src/i18n/translations.ts must declare LOCALE_DIR"
        legacy_parsed = {
            locale: direction
            for locale, direction in re.findall(r"(\w+):\s*'(rtl|ltr)'", legacy.group(1))
        }
        assert legacy_parsed == EXPECTED_DIRECTION, (
            f"the frontend direction table must be {EXPECTED_DIRECTION}, got {legacy_parsed}"
        )

    def test_html_lang_and_dir_follow_the_active_locale(self) -> None:
        context_source = _read(FRONTEND_CONTEXT)
        assert "setAttribute('lang', locale)" in context_source, (
            "<html lang> must follow the active language"
        )
        assert "setAttribute('dir', dir)" in context_source, (
            "<html dir> must follow the active language"
        )
        assert "const dir = LOCALE_DIR[locale];" in context_source, (
            "the document direction must be derived from the active locale"
        )

        direction_source = _read(APPS_WEB_DIRECTION)
        assert "setAttribute('lang', attrs.lang)" in direction_source, (
            "applyDocumentLanguage must set <html lang>"
        )
        assert "setAttribute('dir', attrs.dir)" in direction_source, (
            "applyDocumentLanguage must set <html dir>"
        )
        assert re.search(
            r"documentLanguageAttributes[\s\S]{0,240}lang:\s*locale,\s*dir:\s*resolveDirection\(locale\)",
            direction_source,
        ), "lang and dir must be derived together from the active locale"

    def test_layout_uses_logical_properties_only(self) -> None:
        """SPEC §8.2: the ESLint rule fails the build on physical directions."""
        css_physical = (
            r"(?:^|[;{\s])(?:margin|padding|border)-(?:left|right)\s*:",
            r"(?:^|[;{\s])(?:left|right)\s*:",
            r"text-align\s*:\s*(?:left|right)\b",
            r"float\s*:\s*(?:left|right)\b",
            r"border-(?:left|right)-(?:width|style|color)\s*:",
        )
        markup_physical = (
            r"(?<![\w-])(?:ml|mr|pl|pr)-\d",
            r"(?<![\w-])text-(?:left|right)(?![\w-])",
            r"(?<![\w-])float-(?:left|right)(?![\w-])",
            r"(?<![\w-])border-(?:l|r)(?![\w-])",
        )

        for path, source in _component_sources().items():
            patterns = css_physical if path.suffix == ".css" else markup_physical
            for pattern in patterns:
                match = re.search(pattern, source, re.MULTILINE)
                assert match is None, (
                    f"{_relative(path)} uses the physical direction property {match.group(0)!r}; "
                    "use the logical equivalents (ms/me/ps/pe/start/end/inset-inline)"
                )

        css = _read(FRONTEND_STYLES)
        for logical in ("padding-inline", "margin-inline", "inset-inline", "border-block"):
            assert logical in css, (
                f"the stylesheet must use the logical property {logical!r} so RTL mirrors"
            )

    def test_ltr_islands_wrap_code_paths_and_identifiers(self) -> None:
        """SPEC §8.2: code, paths, URLs and ids always render ``dir="ltr"``."""
        css = _read(FRONTEND_STYLES)
        island = re.search(r"\.ltr-island\s*\{(.*?)\}", css, re.DOTALL)
        assert island, "the stylesheet must define the .ltr-island helper"
        assert "direction: ltr" in island.group(1), ".ltr-island must force direction: ltr"
        assert "unicode-bidi: isolate" in island.group(1), (
            ".ltr-island must isolate the bidirectional text"
        )

        users: list[str] = []
        for path, source in _component_sources().items():
            if path.suffix not in {".ts", ".tsx"}:
                continue
            if "ltr-island" in source:
                users.append(_relative(path))
                assert 'dir="ltr"' in source, (
                    f'{_relative(path)} must mark the Latin island with dir="ltr"'
                )
        assert len(users) >= 2, (
            "the Latin island helper must be used by the screens that render ids, "
            f"statuses and code (found {users})"
        )

    def test_arrow_key_navigation_is_direction_aware(self) -> None:
        """SPEC §8.2: arrow-key navigation mirrors in RTL."""
        offenders: list[str] = []
        for path, source in _component_sources().items():
            if path.suffix not in {".ts", ".tsx"}:
                continue
            if not re.search(r"Arrow(?:Left|Right|Up|Down)", source):
                continue
            if not re.search(r"\b(?:dir|rtl|ltr|LOCALE_DIR|resolveDirection)\b", source):
                offenders.append(_relative(path))
        assert not offenders, (
            f"arrow-key navigation must be direction-aware so it mirrors in RTL: {offenders}"
        )

    def test_directional_glyphs_flip_in_rtl(self) -> None:
        """SPEC §8.2: directional icons (arrows, chevrons) flip in RTL."""
        glyphs = "→←›‹»«▲▼⇄⇅"
        offenders: list[str] = []
        for path, source in _component_sources().items():
            if path.suffix not in {".ts", ".tsx"}:
                continue
            if not any(glyph in source for glyph in glyphs):
                continue
            css_block = _read(FRONTEND_STYLES)
            flipped = '[dir="rtl"]' in css_block and "scaleX(-1)" in css_block
            if not flipped:
                offenders.append(_relative(path))
        assert not offenders, (
            'directional glyphs must flip in RTL (a [dir="rtl"] rule that mirrors '
            f"them is missing): {offenders}"
        )


# --------------------------------------------------------------------------- #
# Accessibility requirements (SPEC §8.2)
# --------------------------------------------------------------------------- #
class TestAccessibilityRequirements:
    """Every accessibility requirement listed in ``docs/SPEC.md`` §8.2."""

    def test_skip_to_content_link_reaches_the_main_region(self) -> None:
        app_source = _read(FRONTEND_APP)
        assert 'href="#main-content"' in app_source, (
            "the app shell must expose a skip-to-content link"
        )
        assert 'className="skip-link"' in app_source, (
            "the skip-to-content link must use the .skip-link class"
        )
        assert '<main id="main-content">' in app_source, (
            "the skip-to-content link must target the main region"
        )
        assert "t('skipToContent')" in app_source, "the skip-to-content label must be translated"

        css = _read(FRONTEND_STYLES)
        assert re.search(r"\.skip-link\s*\{", css), "the stylesheet must style .skip-link"
        assert re.search(r"\.skip-link:focus\s*\{", css), (
            "the skip-to-content link must become visible on focus"
        )

        for locale in LOCALES:
            assert "skipToContent" in _catalogue(locale), (
                f"the skip-to-content label must exist in {locale}"
            )

    def test_focus_rings_are_visible_on_every_interactive_element(self) -> None:
        css = _read(FRONTEND_STYLES)
        rule = re.search(r"([^{}]*:focus-visible[^{}]*)\{([^}]*)\}", css)
        assert rule, "the stylesheet must define a :focus-visible rule"
        selectors = rule.group(1)
        for element in ("button", "input", "select", "a"):
            assert element in selectors, (
                f"the focus ring must apply to {element!r} (selectors: {selectors.strip()})"
            )
        outline = re.search(r"outline:\s*(\d+(?:\.\d+)?)px", rule.group(2))
        assert outline, "the focus ring must draw a visible outline"
        assert float(outline.group(1)) >= 2.0, (
            "the focus outline must be at least 2px wide to be visible"
        )

    def test_interactive_operations_use_semantic_controls(self) -> None:
        """SPEC §8.2: *"full keyboard operation"*."""
        non_interactive = re.compile(
            r"<(?:div|li|span|section|p|td|tr)\b[^>]*?\bonClick", re.MULTILINE
        )
        for path, source in _component_sources().items():
            if path.suffix not in {".ts", ".tsx"}:
                continue
            match = non_interactive.search(source)
            assert match is None, (
                f"{_relative(path)} attaches onClick to a non-interactive element "
                f"({match.group(0)[:60]!r}); use a real <button> so the control is "
                "reachable by keyboard and exposed to assistive technology"
            )

        for path, source in _component_sources().items():
            if path.suffix != ".tsx":
                continue
            for tag in re.findall(r"<button\b[^>]*>", source, re.DOTALL):
                assert "type=" in tag, (
                    f"{_relative(path)} has a <button> without an explicit type: {tag[:60]!r}"
                )

    def test_global_shortcuts_are_exposed_to_assistive_technology(self) -> None:
        app_source = _read(FRONTEND_APP)
        assert "aria-keyshortcuts" in app_source, (
            "the global keyboard shortcuts must be exposed with aria-keyshortcuts"
        )
        assert "Control+K Meta+K" in app_source, (
            "the command palette shortcut must be declared for assistive technology"
        )
        assert "Alt+T" in app_source, "the theme shortcut must be declared"

        panel = FRONTEND_SRC / "components" / "KeyboardShortcutsPanel.tsx"
        assert panel.exists(), "the keyboard shortcuts panel must exist"
        panel_source = _read(panel)
        assert "shortcutPalette" in panel_source and "shortcutTheme" in panel_source, (
            "the shortcuts panel must document the palette and theme shortcuts"
        )
        assert "shortcutDismiss" in panel_source, (
            "the shortcuts panel must document the Escape shortcut"
        )

    def test_custom_controls_expose_aria_roles_and_states(self) -> None:
        sources = "\n".join(
            source for path, source in _component_sources().items() if path.suffix == ".tsx"
        )
        required = (
            'role="dialog"',
            'aria-modal="true"',
            "aria-labelledby=",
            'role="menu"',
            'role="menuitem"',
            "aria-expanded=",
            "aria-haspopup=",
            "aria-label=",
        )
        for attribute in required:
            assert attribute in sources, (
                f"the frontend must expose {attribute!r} on its custom controls "
                "(SPEC §8.2: ARIA roles on all custom controls)"
            )

        app_source = _read(FRONTEND_APP)
        assert re.search(r"<nav\b[^>]*aria-label=\{t\('mainNavigation'\)\}", app_source), (
            "the navigation landmark must carry an accessible name"
        )

    def test_dialogs_are_focus_trapped_and_close_on_escape(self) -> None:
        palette = FRONTEND_SRC / "components" / "CommandPalette.tsx"
        assert palette.exists(), "the command palette dialog must exist"
        palette_source = _read(palette)
        assert 'role="dialog"' in palette_source, "the palette must be a dialog"
        assert 'aria-modal="true"' in palette_source, (
            "the palette must be modal, which promises a focus trap"
        )
        assert "aria-labelledby=" in palette_source, "the dialog must have an accessible name"
        assert "tabIndex={-1}" in palette_source, "the dialog must be programmatically focusable"
        assert ".focus()" in palette_source, "the dialog must take focus when it opens"
        assert "querySelectorAll" in palette_source and "first.focus()" in palette_source, (
            "the dialog must trap the focus between its first and last control"
        )

        app_source = _read(FRONTEND_APP)
        assert "event.key === 'Escape'" in app_source, "Escape must close the dialog"
        assert "setPaletteOpen(false)" in app_source, "Escape must dismiss the command palette"
        assert "paletteTriggerRef.current?.focus()" in app_source, (
            "the focus must return to the control that opened the dialog"
        )

    def test_status_messages_are_announced_through_aria_live(self) -> None:
        sources = "\n".join(
            source for path, source in _component_sources().items() if path.suffix == ".tsx"
        )
        assert 'role="status"' in sources, (
            'toasts must use role="status" so screen readers announce them'
        )
        assert 'aria-live="polite"' in sources, 'toasts must be announced with aria-live="polite"'
        assert 'role="alert"' in sources, 'errors must be announced with role="alert"'

        approvals = _read(FRONTEND_SRC / "pages" / "Approvals.tsx")
        toast = re.search(r"<div[^>]*role=\"status\"[^>]*>", approvals)
        assert toast, "the approvals toast must be a live region"
        assert "aria-live" in toast.group(0), "the approvals toast must declare aria-live"

        chat = _read(FRONTEND_SRC / "pages" / "Chat.tsx")
        assert 'aria-live="polite"' in chat, "the streaming indicator must be announced politely"

    def test_wcag_aa_contrast_holds_in_every_theme(self) -> None:
        """SPEC §8.2: *"WCAG AA contrast in every theme"*."""
        css = _read(FRONTEND_STYLES)
        themes = (("dark", ":root"), ("light", '[data-theme="light"]'))

        for theme_name, selector in themes:
            tokens = _css_tokens(css, selector)
            for required in ("bg", "surface", "surface-elevated", "text", "muted", "accent"):
                assert required in tokens, (
                    f"the {theme_name} theme must declare the --nx-{required} token"
                )

            checks: list[tuple[str, str, str, float]] = []
            for surface in ("bg", "surface", "surface-elevated"):
                checks.append((f"text on {surface}", tokens["text"], tokens[surface], 4.5))
                checks.append((f"muted on {surface}", tokens["muted"], tokens[surface], 4.5))
            if "accent-contrast" in tokens:
                checks.append(
                    ("button label on accent", tokens["accent-contrast"], tokens["accent"], 4.5)
                )
                checks.append(
                    ("button label on danger", tokens["accent-contrast"], tokens["danger"], 4.5)
                )
            for surface in ("bg", "surface"):
                checks.append((f"accent on {surface}", tokens["accent"], tokens[surface], 4.5))
                checks.append((f"danger on {surface}", tokens["danger"], tokens[surface], 4.5))

            failures = [
                f"{theme_name}: {label} {foreground} on {background} = {ratio:.2f}:1 "
                f"(needs {minimum}:1)"
                for label, foreground, background, minimum in checks
                if (ratio := _contrast_ratio(foreground, background)) < minimum
            ]
            assert not failures, "WCAG AA contrast violations:\n" + "\n".join(failures)

    def test_axe_checks_run_in_playwright_for_every_locale(self) -> None:
        pages_spec = _read(A11Y_TESTS / "pages.a11y.spec.ts")
        assert "expectNoAxeViolations" in pages_spec, (
            "the Playwright accessibility suite must run axe on every main page"
        )

        support = _read(A11Y_TESTS / "support" / "pages.ts")
        declared = re.search(r"A11Y_LOCALES\s*=\s*\[([^\]]+)\]", support)
        assert declared, "the Playwright suite must declare its locales"
        locales = re.findall(r"'([a-z]{2})'", declared.group(1))
        assert set(locales) == set(LOCALES), f"the axe suite must cover {LOCALES}, got {locales}"

        axe_support = _read(A11Y_TESTS / "support" / "axe.ts")
        for tag in ("wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"):
            assert tag in axe_support, f"the axe run must include the {tag} rule set"

        config = _read(A11Y_TESTS / "playwright.config.ts")
        assert re.search(r"testMatch:[^\n]*a11y[^\n]*spec", config), (
            "the a11y Playwright config must select the a11y specs"
        )

        package = json.loads(_read(PACKAGE_JSON))
        assert "test:a11y" in package["scripts"], "package.json must expose the a11y suite"

    def test_axe_gate_is_proven_non_vacuous_by_the_negative_control_harness(self) -> None:
        harness = A11Y_TESTS / "harness.a11y.spec.ts"
        assert harness.exists(), (
            "the negative-control harness must exist so a green axe gate cannot be "
            "a broken axe integration"
        )
        harness_source = _read(harness)
        for rule in ("image-alt", "button-name", "color-contrast", "html-has-lang"):
            assert rule in harness_source, f"the harness must prove that axe still reports {rule!r}"

    def test_the_axe_and_screenshot_gate_is_scheduled_in_ci(self) -> None:
        """SPEC §9: the E2E gate includes RTL screenshots and axe checks.

        A suite that exists but is not scheduled proves nothing (AGENTS.md §2,
        evidence-only reporting), so the workflow itself is asserted: the axe /
        RTL screenshot suite must be its own merge-blocking CI job, the
        dependency-free baseline inventory check must run in the always-on
        `validate` job, and the fresh captures must be uploaded as an artifact so
        a failure can be diagnosed without a local browser.
        """
        workflow = _read(CI_WORKFLOW)

        assert re.search(r"^ {2}a11y:\s*$", workflow, re.MULTILINE), (
            "ci.yml must declare a dedicated `a11y` job for the axe and RTL/LTR "
            "screenshot gate (a regression must turn a job named after it red)"
        )
        assert "npm run test:a11y" in workflow, "the a11y CI job must run the axe/RTL suite"
        assert "node tests/ci/check-a11y-snapshots.mjs" in workflow, (
            "CI must run the dependency-free RTL/LTR baseline inventory check"
        )
        assert re.search(r"playwright install[^\n]*chromium", workflow), (
            "the a11y CI job must install the Chromium the axe run needs"
        )
        assert "a11y-rtl-screenshots" in workflow, (
            "the a11y CI job must upload its captures so a failure is diagnosable"
        )

        # The inventory check is cheap and needs no browser, so it must also run
        # in the always-on `validate` job: a pull request that adds a page and
        # forgets its baselines fails even when the browser job never runs.
        validate_job = workflow.index("\n  validate:\n")
        typecheck_job = workflow.index("\n  typecheck:\n")
        inventory_step = workflow.index("node tests/ci/check-a11y-snapshots.mjs")
        assert validate_job < inventory_step < typecheck_job, (
            "the RTL/LTR baseline inventory check must run inside the always-on "
            "`validate` job (before `typecheck`)"
        )

        # The a11y job must stay backend-independent: its fixtures are mocked, so
        # a red run is an accessibility/RTL defect and never a missing service.
        a11y_job = workflow[workflow.index("\n  a11y:\n") :]
        a11y_job = a11y_job.split("\n  containers:")[0]
        assert not re.search(r"^ {4}services:", a11y_job, re.MULTILINE), (
            "the a11y job must not depend on backend services"
        )
        assert re.search(r"^ {8}if: .*hashFiles\('tests/a11y/\*\*'\)", a11y_job, re.MULTILINE), (
            "the a11y job must keep its presence guards at the step level"
        )

    def test_the_a11y_ci_job_has_a_dependency_free_negative_control(self) -> None:
        """The baseline gate must be proven to fail, not assumed to.

        `tests/ci/check-a11y-snapshots.mjs` is only worth its place in CI if a
        missing / orphaned / corrupt baseline actually turns it red. That
        behaviour is exercised by
        `frontend/src/__tests__/a11y-snapshot-gate.test.ts`; assert the suite is
        there so the negative control cannot be deleted while the gate stays.
        """
        gate_test = FRONTEND_SRC / "__tests__" / "a11y-snapshot-gate.test.ts"
        assert gate_test.exists(), (
            "the RTL/LTR baseline gate needs a behavioural test proving it fails on drift"
        )
        source = _read(gate_test)
        assert "check-a11y-snapshots.mjs" in source, (
            "the negative-control test must execute the real CI checker"
        )
        for scenario in ("orphan", "missing", "PNG"):
            assert scenario.lower() in source.lower(), (
                f"the negative-control test must cover the {scenario} drift scenario"
            )

    def test_rtl_and_ltr_screenshots_are_committed_for_every_main_page(self) -> None:
        """SPEC §8.2: *"Playwright takes RTL and LTR screenshots of every main page"*."""
        targets = _declared_screenshot_targets()
        assert targets, "the Playwright screenshot suite must declare its targets"

        main_pages = _main_page_slugs()
        assert len(main_pages) >= 7, "the main page inventory must list every screen"
        for locale in ("ar", "en"):
            covered = {slug for target_locale, slug in targets if target_locale == locale}
            missing = sorted(set(main_pages) - covered)
            assert not missing, (
                f"the {locale} screenshot suite must cover every main page; missing {missing}"
            )

        for locale, slug in sorted(targets):
            direction = "ltr" if locale == "en" else "rtl"
            path = SCREENSHOT_ROOT / f"{locale}-{direction}" / f"{slug}.png"
            assert path.exists(), f"missing committed screenshot: {_relative(path)}"
            size = _png_size(path)
            assert size == (SCREENSHOT_WIDTH, SCREENSHOT_HEIGHT), (
                f"{_relative(path)} must be a {SCREENSHOT_WIDTH}x{SCREENSHOT_HEIGHT} "
                f"PNG, got {size}"
            )


# --------------------------------------------------------------------------- #
# The suite itself is anchored to the specification and to the quality gate
# --------------------------------------------------------------------------- #
class TestSuiteAnchoring:
    def test_the_spec_states_the_requirements_this_suite_enforces(self) -> None:
        spec = _read(SPEC_PATH)
        for requirement in SPEC_ACCESSIBILITY_REQUIREMENTS:
            assert requirement in spec, (
                f"docs/SPEC.md must state the accessibility requirement {requirement!r} "
                "that this suite enforces"
            )
        assert "A test fails if any translation key is missing in any locale." in spec, (
            "docs/SPEC.md must require a failing test for a missing translation key"
        )
        assert "Arabic (default), English, Persian" in spec, (
            "docs/SPEC.md must require Arabic, English and Persian"
        )

    def test_the_i18n_accessibility_suite_is_part_of_the_project_quality_gate(self) -> None:
        check_script = _read(CHECK_SCRIPT)
        assert "tests/test_i18n_accessibility.py" in check_script, (
            "scripts/check.sh must run tests/test_i18n_accessibility.py so the "
            "i18n/accessibility gate is part of the CI quality gate"
        )

    def test_the_ui_guide_documents_the_rtl_and_accessibility_rules(self) -> None:
        guide = _read(UI_GUIDE)
        for locale in LOCALES:
            assert f"`{locale}`" in guide, f"the UI guide must document the {locale} locale"
        assert "RTL" in guide and "LTR" in guide, "the UI guide must document both directions"
        for rule in (".ltr-island", ":focus-visible"):
            assert rule in guide, f"the UI guide must document the {rule} rule"
        assert "main-content" in guide or "تخط" in guide, (
            "the UI guide must document the skip-to-content link"
        )
