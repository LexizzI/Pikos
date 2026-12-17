# Pikos

Pikos is a small terminal app that shows discounted games from Steam's featured
deals. It works on Linux and macOS and does not need a Steam account or API key.

By default, it uses the Spain store region, shows prices in euros, and displays
English game titles.

## 1. Install

You need Python 3.9 or newer and `pipx`.

On Ubuntu or Debian:

```sh
sudo apt update
sudo apt install pipx
pipx ensurepath
```

On macOS with Homebrew:

```sh
brew install pipx
pipx ensurepath
```

Close and reopen the terminal after `pipx ensurepath`. Then install Pikos:

```sh
git clone https://github.com/LexizzI/Pikos.git
cd Pikos
pipx install .
```

## 2. Create your settings file

Run this once:

```sh
pikos --init-config
```

The file is created at `~/.config/pikos/config.ini`, or under
`$XDG_CONFIG_HOME` if that variable is set.

Open the file in a text editor. For example, on Linux:

```sh
nano "${XDG_CONFIG_HOME:-$HOME/.config}/pikos/config.ini"
```

On macOS, open it in TextEdit:

```sh
open -e "${XDG_CONFIG_HOME:-$HOME/.config}/pikos/config.ini"
```

This example keeps games discounted by at least 40%, costing no more than 20
euros, whose titles contain “roguelike” or “rpg”, and excludes titles
containing “sports”:

```ini
[pikos]
country = es
language = english
currency = EUR
limit = 3
min_discount = 40
max_price = 20
include = roguelike, rpg
exclude = sports
ttl = 900
timeout = 2.5
```

Save the file. Pikos reads it automatically each time you run the command.

## 3. Run Pikos

```sh
pikos
```

To show deals whenever a new terminal starts, add this one line to
`~/.bashrc` or `~/.zshrc`:

```sh
pikos
```

## Change settings for one run

Command-line options temporarily override the settings file:

```sh
pikos --min-discount 60 --max-price 15
pikos --include "rpg,strategy" --exclude "sports"
pikos --country us --currency USD
pikos --limit 5
```

The country selects Steam's store region; currency filters the returned deals.
Keep them matched (for example, `es` and `EUR`). Title matching ignores
capitalization. If you set multiple include terms, a title can match any of
them; excluded terms always remove a match.

## What Pikos shows

- Steam's featured deals, not every discounted game on Steam.
- Discounted games that match your configured filters.
- Up to three results by default.
- Results cached for 15 minutes; the last saved results are used if Steam is
  temporarily unavailable.

Genre and Steam-tag filters are not supported yet. Run `pikos --help` to see
all options. `pikos --no-cache` skips saved results and contacts Steam directly.

## License

MIT. See [LICENSE](LICENSE).
