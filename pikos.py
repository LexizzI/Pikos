#!/usr/bin/env python3
"""Print a compact list of current Steam Store deals."""

from __future__ import annotations

import argparse
import configparser
import json
import os
import re
import sys
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_URL = "https://store.steampowered.com/api/featuredcategories/"
USER_AGENT = "pikos/0.1"
CONFIG_DEFAULTS = {
    "country": "es",
    "language": "english",
    "currency": "EUR",
    "limit": "3",
    "min_discount": "0",
    "max_price": "",
    "include": "",
    "exclude": "",
    "ttl": "900",
    "timeout": "2.5",
}
ZERO_DECIMAL_CURRENCIES = {
    "BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG",
    "RWF", "UGX", "UYI", "VND", "VUV", "XAF", "XOF", "XPF",
}
THREE_DECIMAL_CURRENCIES = {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}
ANSI_ESCAPE_RE = re.compile(
    r"\x1B\[[0-?]*[ -/]*[@-~]"
    r"|\x1B\][\s\S]*?(?:\x07|\x1B\\|\x9C)"
    r"|\x1B[PX^_][\s\S]*?\x1B\\"
    r"|\x1B[\x40-\x5f]"
    r"|\x9B[0-?]*[ -/]*[@-~]"
    r"|\x9D[\s\S]*?(?:\x07|\x9C)"
)
CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def default_config_path() -> Path:
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return config_home / "pikos" / "config.ini"


def create_config(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    config = configparser.ConfigParser(interpolation=None)
    config["pikos"] = CONFIG_DEFAULTS
    with path.open("x", encoding="utf-8") as config_file:
        config.write(config_file)


def load_config(path: Path) -> dict[str, str]:
    if not path.exists():
        return CONFIG_DEFAULTS.copy()

    config = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding="utf-8") as config_file:
            config.read_file(config_file)
    except (OSError, UnicodeError, configparser.Error) as error:
        raise ValueError(f"could not read config file {path}: {error}") from error

    if not config.has_section("pikos"):
        raise ValueError(f"config file must contain a [pikos] section: {path}")
    settings = dict(config.items("pikos"))
    unknown = settings.keys() - CONFIG_DEFAULTS.keys()
    if unknown:
        raise ValueError(f"unknown config setting(s): {', '.join(sorted(unknown))}")
    return {**CONFIG_DEFAULTS, **settings}


def cache_path(cache_dir: Path, country: str, language: str) -> Path:
    return cache_dir / f"specials-{country}-{language}.json"


def parse_deals(payload: Any) -> list[dict[str, Any]]:
    try:
        items = payload["specials"]["items"]
    except (TypeError, KeyError) as error:
        raise ValueError("Steam returned an unexpected response") from error

    if not isinstance(items, list):
        raise ValueError("Steam returned an unexpected response")
    return [
        item
        for item in items
        if isinstance(item, dict) and int(item.get("discount_percent", 0) or 0) > 0
    ]


def fetch_deals(country: str, language: str, timeout: float) -> list[dict[str, Any]]:
    query = urlencode({"cc": country, "l": language})
    request = Request(f"{API_URL}?{query}", headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return parse_deals(payload)


def read_cache(path: Path) -> tuple[float, list[dict[str, Any]]] | None:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        deals = parse_deals(saved["payload"])
        fetched_at = float(saved["fetched_at"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None
    return fetched_at, deals


def write_cache(path: Path, deals: list[dict[str, Any]], fetched_at: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"fetched_at": fetched_at, "payload": {"specials": {"items": deals}}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def get_deals(
    country: str,
    language: str,
    timeout: float,
    ttl: int,
    cache_dir: Path,
    use_cache: bool = True,
) -> tuple[list[dict[str, Any]], bool]:
    path = cache_path(cache_dir, country, language)
    cached = read_cache(path) if use_cache else None
    now = time.time()
    if cached and now - cached[0] < ttl:
        return cached[1], True

    try:
        deals = fetch_deals(country, language, timeout)
    except (URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as error:
        if cached:
            print(f"pikos: using cached deals; refresh failed: {error}", file=sys.stderr)
            return cached[1], True
        raise RuntimeError(f"could not fetch Steam deals: {error}") from error

    if use_cache:
        try:
            write_cache(path, deals, now)
        except OSError as error:
            print(f"pikos: could not save cache: {error}", file=sys.stderr)
    return deals, False


def format_price(minor_units: Any, currency: str) -> str:
    try:
        exponent = currency_exponent(currency)
        amount = Decimal(int(minor_units)) / (10**exponent)
    except (TypeError, ValueError):
        return "price unavailable"
    formatted = f"{amount:,.{exponent}f}"
    symbols = {"EUR": "€", "USD": "$", "GBP": "£", "JPY": "¥"}
    symbol = symbols.get(currency)
    return f"{symbol}{formatted}" if symbol else f"{formatted} {currency}"


def currency_exponent(currency: str) -> int:
    if currency in ZERO_DECIMAL_CURRENCIES:
        return 0
    if currency in THREE_DECIMAL_CURRENCIES:
        return 3
    return 2


def parse_discount(value: str) -> int:
    discount = int(value)
    if not 0 <= discount <= 100:
        raise ValueError("must be between 0 and 100")
    return discount


def parse_price(value: str | Decimal) -> Decimal | None:
    if isinstance(value, Decimal):
        price = value
    elif not value.strip():
        return None
    else:
        try:
            price = Decimal(value)
        except InvalidOperation as error:
            raise ValueError("must be a valid amount") from error
    if not price.is_finite() or price <= 0:
        raise ValueError("must be greater than zero")
    return price


def parse_terms(value: str) -> list[str]:
    return [term.strip().casefold() for term in value.split(",") if term.strip()]


def minor_price(price: Decimal, currency: str) -> int:
    scale = Decimal(10) ** currency_exponent(currency)
    return int((price * scale).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def sanitize_terminal_text(value: Any) -> str:
    text = ANSI_ESCAPE_RE.sub("", str(value))
    return " ".join(CONTROL_CHAR_RE.sub(" ", text).split())


def filter_deals(
    deals: list[dict[str, Any]],
    currency: str,
    min_discount: int,
    max_price: Decimal | None,
    include: list[str],
    exclude: list[str],
) -> list[dict[str, Any]]:
    price_limit = minor_price(max_price, currency) if max_price is not None else None
    filtered = []
    for deal in deals:
        if str(deal.get("currency", "")).upper() != currency:
            continue
        if int(deal.get("discount_percent", 0) or 0) < min_discount:
            continue
        name = str(deal.get("name", "")).casefold()
        if include and not any(term in name for term in include):
            continue
        if any(term in name for term in exclude):
            continue
        if price_limit is not None:
            try:
                final_price = int(deal["final_price"])
            except (KeyError, TypeError, ValueError):
                continue
            if final_price > price_limit:
                continue
        filtered.append(deal)
    return filtered


def render(deals: list[dict[str, Any]], limit: int, cached: bool, color: bool) -> str:
    title = "Pikos · Steam deals"
    if cached:
        title += " · cached"
    lines = [title]
    for deal in deals[:limit]:
        name = sanitize_terminal_text(deal.get("name", "Unnamed game"))
        discount = int(deal.get("discount_percent", 0) or 0)
        currency = str(deal.get("currency", ""))
        original = format_price(deal.get("original_price"), currency)
        final = format_price(deal.get("final_price"), currency)
        line = f"  {name} · -{discount}% · {original} → {final}"
        if color:
            line = f"\033[2m{line}\033[0m"
            line = line.replace(f"-{discount}%", f"\033[32m-{discount}%\033[0m")
        lines.append(line)
    if not deals:
        lines.append("  No featured deals match your settings.")
    return "\n".join(lines)


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return number


def cli_discount(value: str) -> int:
    try:
        return parse_discount(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def cli_price(value: str) -> Decimal:
    try:
        price = parse_price(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    if price is None:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return price


def resolve_value(
    name: str,
    cli_value: Any,
    settings: dict[str, str],
    converter: Any,
    environment_value: str | None = None,
) -> Any:
    value = cli_value
    if value is None:
        value = environment_value if environment_value is not None else settings[name]
    return converter(value)


def parse_currency(value: str) -> str:
    currency = value.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("must be a three-letter currency code, such as EUR")
    return currency


def parse_language(value: str) -> str:
    language = value.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", language):
        raise ValueError(
            "language must contain only letters, numbers, underscores, or hyphens"
        )
    return language


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pikos — show featured Steam deals.")
    parser.add_argument("--config", type=Path, default=default_config_path(), help="path to the config file")
    parser.add_argument("--init-config", action="store_true", help="create a config file with default settings and exit")
    parser.add_argument("--country", help="Steam Store country code (default: es)")
    parser.add_argument("--language", help="Steam Store language (default: english)")
    parser.add_argument("--currency", help="only show deals in this currency (default: EUR)")
    parser.add_argument("--limit", type=positive_int, help="maximum number of games (default: 3)")
    parser.add_argument("--min-discount", type=cli_discount, help="minimum discount percentage")
    parser.add_argument("--max-price", type=cli_price, help="maximum final price in the selected currency")
    parser.add_argument("--include", action="append", help="only include titles matching these comma-separated terms")
    parser.add_argument("--exclude", action="append", help="exclude titles matching these comma-separated terms")
    parser.add_argument("--ttl", type=int, help="cache lifetime in seconds (default: 900)")
    parser.add_argument("--timeout", type=float, help="network timeout in seconds (default: 2.5)")
    parser.add_argument("--no-cache", action="store_true", help="skip reading and writing the cache")
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "pikos",
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)

    if args.init_config:
        try:
            create_config(args.config)
        except FileExistsError:
            print(f"pikos: config file already exists: {args.config}", file=sys.stderr)
            return 1
        except OSError as error:
            print(f"pikos: could not create config file: {error}", file=sys.stderr)
            return 1
        print(f"Created config file: {args.config}")
        return 0

    try:
        settings = load_config(args.config)
        country = resolve_value(
            "country", args.country, settings, str, os.environ.get("PIKOS_COUNTRY")
        ).lower()
        language = resolve_value(
            "language",
            args.language,
            settings,
            parse_language,
            os.environ.get("PIKOS_LANGUAGE"),
        )
        currency = resolve_value("currency", args.currency, settings, parse_currency)
        limit = resolve_value("limit", args.limit, settings, positive_int)
        min_discount = resolve_value(
            "min_discount", args.min_discount, settings, parse_discount
        )
        max_price = resolve_value("max_price", args.max_price, settings, parse_price)
        include = (
            [term for value in args.include for term in parse_terms(value)]
            if args.include is not None
            else parse_terms(settings["include"])
        )
        exclude = (
            [term for value in args.exclude for term in parse_terms(value)]
            if args.exclude is not None
            else parse_terms(settings["exclude"])
        )
        ttl = resolve_value("ttl", args.ttl, settings, int)
        timeout = resolve_value("timeout", args.timeout, settings, float)
        if not re.fullmatch(r"[a-zA-Z]{2}", country):
            raise ValueError("country must be a two-letter code")
        if ttl < 0:
            raise ValueError("cache lifetime cannot be negative")
        if timeout <= 0:
            raise ValueError("network timeout must be greater than zero")
    except (OSError, ValueError, configparser.Error, argparse.ArgumentTypeError) as error:
        print(f"pikos: invalid configuration: {error}", file=sys.stderr)
        return 2

    try:
        deals, cached = get_deals(
            country,
            language,
            timeout,
            ttl,
            args.cache_dir,
            use_cache=not args.no_cache,
        )
    except RuntimeError as error:
        print(f"pikos: {error}", file=sys.stderr)
        return 1

    deals = filter_deals(deals, currency, min_discount, max_price, include, exclude)
    print(render(deals, limit, cached, sys.stdout.isatty() and "NO_COLOR" not in os.environ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
