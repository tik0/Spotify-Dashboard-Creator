# Spotify Dashboard Creator

## Quickstart

Use this app to create album dashboards from Spotify artists.
A dashboard shows the albums of one artist as linked cover images.
Home Assistant dashboards are currently supported.

The app has two separate commands:

- `spotify-getter` reads the album list of one artist from Spotify and
  saves it in a JSON file. It is the only command that uses the network.
- `ha-dashboard-creator` reads that JSON file and writes a dashboard YAML
  file. It works offline.

The app writes files only. It does not install a dashboard in Home Assistant.
This project is not affiliated with Spotify. See the [disclaimer](#disclaimer).

Run these commands from the repository root.

### 1. Install the tools

Install [uv](https://docs.astral.sh/uv/getting-started/installation/).
The app needs Python 3.14 or later. uv can install Python for you.

```text
uv sync --locked
```

The app uses the same Python code on Linux, macOS and Windows.

### 2. Set Spotify credentials

The getter needs the Client ID and Client Secret of a Spotify developer app.
Client Credentials access is sufficient for public album data. No user login
or playlist scope is needed. Spotify app-mode and quota rules still apply.
While the app is in development mode, its owner needs a Spotify Premium
account. See the
[Spotify quota modes](https://developer.spotify.com/documentation/web-api/concepts/quota-modes).

To get the credentials:

1. Sign in to the
   [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).
2. Select **Create app**. Enter a name and a description. Accept the Developer
   Terms of Service. If the form asks for a redirect URI, enter
   `http://127.0.0.1:8080`. The app does not use it. If the form asks which
   API you use, select the Web API.
3. Open the settings of the new app. Copy the Client ID and the Client Secret.
4. Set both values in your shell as shown below.

On Linux or macOS, enter:

```sh
export SPOTIFY_CLIENT_ID="YOUR_CLIENT_ID"
export SPOTIFY_CLIENT_SECRET="YOUR_CLIENT_SECRET"
```

On Windows, enter these commands in PowerShell:

```powershell
$env:SPOTIFY_CLIENT_ID = "YOUR_CLIENT_ID"
$env:SPOTIFY_CLIENT_SECRET = "YOUR_CLIENT_SECRET"
```

These settings apply to the current shell. Keep real credentials out of files
and Git. Command-line secrets can appear in shell history and process lists.

### 3. Collect the Spotify album data

The getter retrieves every page and stores the complete Spotify album JSON
objects in one versioned data-contract file:

```text
uv run spotify-getter https://open.spotify.com/intl-de/artist/0vLsqW05dyLvjuKKftAEGA --output spotify_albums/Die_drei_Fragezeichen_kids.json
```

To collect the market-filtered listing for Germany, use:

```text
uv run spotify-getter https://open.spotify.com/intl-de/artist/0vLsqW05dyLvjuKKftAEGA --output spotify_albums/Die_drei_Fragezeichen_kids-DE.json --market DE
```

The [JSON Schema](src/spotify_dashboards/spotify-albums.schema.json) defines
the versioned envelope. The getter validates what it writes; the creator
validates what it reads. The `albums` array retains each complete Spotify
album object from the API response, including image URLs and dimensions.

### 4. Create or tune the dashboard

```text
uv run ha-dashboard-creator spotify_albums/Die_drei_Fragezeichen_kids.json --output ha_dashboards/Die_drei_Fragezeichen_kids.yaml
```

The creator works offline. You can experiment with layout, sorting, missing
cover handling, and minimum cover dimensions without repeating Spotify
requests:

```text
uv run ha-dashboard-creator spotify_albums/Die_drei_Fragezeichen_kids.json --output ha_dashboards/Die_drei_Fragezeichen_kids.yaml --sort title --min-cover-width 640
```

The getter and creator are separate commands in the same install. The creator
does not modify the collection file. Neither command installs the dashboard in
Home Assistant; keep layout changes in the template.

Both tools refuse an existing output path before reading input, checking
credentials, making requests or creating logs. Use `-f` to overwrite it:

```text
uv run spotify-getter https://open.spotify.com/artist/0vLsqW05dyLvjuKKftAEGA --output spotify_albums/Die_drei_Fragezeichen_kids.json -f
uv run ha-dashboard-creator spotify_albums/Die_drei_Fragezeichen_kids.json --output ha_dashboards/HA_die-drei-Fragezeichen.yaml -f
```

With `-f`, the tool generates fresh output. It does not read, compare, merge or
adapt the existing output. Failed runs preserve the existing file.
Complete output is published atomically. Without `-f`, a file created by
another process during the run is not overwritten.

The [current requirements](docs/requirements.md) are the authoritative behavior
reference. They separate approved behavior from acceptance evidence.

### Getter arguments (`spotify-getter`)

| Argument | Values and default | Meaning and behavior |
| --- | --- | --- |
| `ARTIST_URL` | Required HTTPS Spotify artist URL | Select the artist. Locale-prefixed URLs are accepted. Album and playlist URLs are rejected. URLs with credentials or a port other than 443 are rejected. |
| `--output PATH` | Required file path | Write the collection JSON file. Refuse an existing path before other run actions unless `-f` is set. |
| `-f` | Flag; default: off | Overwrite existing output without reading or comparing it. Failed retrieval preserves the existing file. |
| `--market CODE` | Assigned ISO 3166-1 alpha-2 country code; default: none | Use Spotify's market-filtered album listing. Check album availability, not every track. Some tracks may be unavailable. Codes are case-insensitive. Without this option, no country check is made. |
| `--album-limit N` | Integer 1–50; default: 50 | Set album items per API page. All pages are still read. This is not a total album limit. Spotify can reject a value with HTTP 400 `Invalid limit`; try a smaller value, such as `1`. The tool does not reduce it automatically. |
| `--rate-limit N` | Positive integer; default: 6 | Allow at most N Spotify API attempts per rolling 30 seconds. Wait before a request if no slot is free. Token, album and retry attempts share the budget. |
| `--min-delay MS` | Integer at least 0; default: 10 | Sleep this many milliseconds before each Spotify API attempt. `0` disables this extra delay. Rate-limit and `Retry-After` waits still apply. |
| `--client-id ID` | Default: `SPOTIFY_CLIENT_ID` | Use a developer app Client ID. An explicit value requires an explicit `--client-secret`. |
| `--client-secret SECRET` | Default: `SPOTIFY_CLIENT_SECRET` | Use a developer app Client Secret. Prefer the environment variable. An explicit value requires an explicit `--client-id`. |
| `--access-token TOKEN` | Default: `SPOTIFY_ACCESS_TOKEN` | Use an existing app-only token instead of developer credentials. Do not combine explicit token and credential options. |
| `--ignore-certificate-errors` | Flag; default: off | Disable server certificate and hostname verification for this run's token and album requests. Unsafe: credentials and data can be intercepted. Print a warning even with logs disabled. |
| `--verbose` | Flag; default: off | Write logs to stdout. Errors always go to stderr. |
| `--log-dir DIR` | Default: none | Save logs in a timestamped `.log` file. Create the directory if needed. |
| `--log-level LEVEL` | `TRACE`, `DEBUG`, `INFO`, `SUCCESS`, `WARNING`, `ERROR`, `CRITICAL`; default: `INFO` | Set the minimum log level. Values are case-insensitive. This option needs `--verbose` or `--log-dir` to enable a destination. Required errors are not filtered. |
| `-h`, `--help` | Flag | Show help and exit. Make no API requests. |
| `--version` | Flag | Print `spotify-getter 0.2.0` and exit with code 0. No artist URL, output path or credentials are needed. Make no API requests. |

### Creator arguments (`ha-dashboard-creator`)

| Argument | Values and default | Meaning and behavior |
| --- | --- | --- |
| `ALBUMS_JSON` | Required file path | Read a versioned collection that conforms to the packaged JSON Schema. |
| `--output PATH` | Required file path | Write this dashboard. Refuse an existing path before other run actions unless `-f` is set. The path must not select a template. |
| `-f` | Flag; default: off | Overwrite existing output without reading or comparing it. Failed creation preserves the existing file. |
| `--template PATH` | Default: `HA_template_die-drei-Fragezeichen.yaml` included in the package | Use a custom YAML template. It must have exactly one grid with Spotify album picture cards. The first album card supplies card settings. |
| `--if-missing-cover MODE` | `skip`, `text` or `error`; default: `text` | If no suitable cover URL is in the JSON file, omit the card (`skip`), use a linked text-only button (`text`), or stop without writing the output (`error`). The creator does not check remote image availability. |
| `--min-cover-width PIXELS` | Positive integer; default: `300` | Prefer recorded cover images at least this many pixels wide. |
| `--min-cover-height PIXELS` | Positive integer; default: `300` | Prefer recorded cover images at least this many pixels high. |
| `--sort MODE` | `date` or `title`; default: `date` | Sort by release date or original album title, descending. Equal values sort by Spotify album ID, ascending. |
| `-r` | Flag; default: off | Reverse the selected sort to ascending: oldest date or lowest title first. Equal values still sort by Spotify album ID, ascending. |
| `--verbose` | Flag; default: off | Write logs to stdout. Errors always go to stderr. |
| `--log-dir DIR` | Default: none | Save logs in a timestamped `.log` file. Create the directory if needed. |
| `--log-level LEVEL` | `TRACE`, `DEBUG`, `INFO`, `SUCCESS`, `WARNING`, `ERROR`, `CRITICAL`; default: `INFO` | Set the minimum log level. Values are case-insensitive. This option needs `--verbose` or `--log-dir` to enable a destination. |
| `-h`, `--help` | Flag | Show help and exit. No file is written. |
| `--version` | Flag | Print `ha-dashboard-creator 0.2.0` and exit with code 0. No input or output path is needed. |

## Disclaimer

This project is independent. It is not affiliated with, endorsed by or
sponsored by Spotify or Home Assistant. Their names belong to their owners.

Use of the Spotify Web API is subject to the
[Spotify Developer Terms](https://developer.spotify.com/terms) and the
[Spotify Developer Policy](https://developer.spotify.com/policy).
Album data, cover images and links in collection files and dashboards come
from Spotify. Check these terms before you share or publish them.

Explicit authentication options override environment settings. An incomplete
explicit credential pair is an error. Environment settings must select either
a token or a complete credential pair, not both. See the
[Client Credentials guide](https://developer.spotify.com/documentation/web-api/tutorials/client-credentials-flow).

### Proxy settings

The getter uses HTTPX's environment settings on Windows, Linux and macOS.
No proxy command-line option is needed. The same settings apply to the token
request and every album page.

| Variable | Behavior |
| --- | --- |
| `HTTPS_PROXY` / `https_proxy` | Proxy URL for Spotify HTTPS requests. Overrides `ALL_PROXY`. |
| `ALL_PROXY` / `all_proxy` | Fallback proxy URL when no HTTPS proxy is set. |
| `HTTP_PROXY` / `http_proxy` | Proxy for HTTP destinations only. Spotify uses HTTPS, so this setting alone does not route Spotify requests. |
| `NO_PROXY` / `no_proxy` | Comma-separated hosts to access directly. For example, `.spotify.com` bypasses the proxy for Spotify. `*` bypasses all proxies. |
| `SSL_CERT_FILE` / `SSL_CERT_DIR` | Trusted certificate file or OpenSSL-style certificate directory. Use these if your organization supplies a CA certificate for TLS inspection. TLS verification stays enabled unless `--ignore-certificate-errors` is set. |

Use one spelling per variable. On case-sensitive systems, lowercase proxy
names take precedence if both forms are set. Windows environment names are
case-insensitive.

For an HTTP proxy that tunnels HTTPS connections, use an `http://` proxy URL,
even in `HTTPS_PROXY`. Use `https://` only if the proxy itself accepts TLS.

Linux or macOS:

```sh
export HTTPS_PROXY="http://proxy.example:8080"
export NO_PROXY="localhost,127.0.0.1"
```

Windows PowerShell:

```powershell
$env:HTTPS_PROXY = "http://proxy.example:8080"
$env:NO_PROXY = "localhost,127.0.0.1"
```

HTTPX supports Basic proxy authentication with
`http://USER:PASSWORD@proxy.example:8080`. Percent-encode reserved characters
in the username and password. Set real values securely in the environment;
do not save them in repository files or paste them into reports.
Automatic Windows sign-in, NTLM and Kerberos proxy authentication are not
provided. Ask your network administrator for a supported proxy endpoint or
an approved local authentication helper if these are required.

PAC scripts (including `WSL_PAC_URL`) are not evaluated.
Set the explicit proxy URL from your network configuration for portable
behavior. Do not rely on platform-specific system proxy discovery.
The offline dashboard creator does not need a proxy.

A `ProxyError` means proxy handling was attempted; it does not mean that proxy
variables were ignored. HTTP 407 means the proxy requires authentication.
Other tunnel failures can mean that the proxy rejected the destination.
Check network policy for `accounts.spotify.com:443` and `api.spotify.com:443`.
The getter reports safe guidance without logging proxy URLs, credentials or
raw proxy error text. A failure preserves the existing collection file; it
does not retry directly without the proxy.

Client-setup failures report the category, a safe reason and exception type.
They list configured environment variable names but omit all values.
For example, `proxy configuration; invalid URL port (InvalidURL)` means the
proxy URL needs correction. `TLS certificate configuration; file or directory
not found (FileNotFoundError)` means certificate setup could not load a path.
An unclassified failure stays labelled `HTTP client configuration`.
These failures happen before any HTTP request. Spotify credentials have not
been checked, and no server certificate has been received.
An HTTP 407 response instead means proxy authentication failed; a Spotify
HTTP 401 or 403 response means Spotify rejected authentication.

Prefer configuring your organization's CA certificate with `SSL_CERT_FILE`.
For a temporary, unsafe workaround, add `--ignore-certificate-errors` to the
getter command. This disables server certificate and hostname verification
for the token request and all album pages, including connections through an
HTTP proxy. It also ignores certificate-file environment settings for those
connections. A warning goes to stderr even when logs are off.
Credentials and data can be intercepted. Do not use this flag for normal runs.
It does not bypass proxy authentication or other request failures.

## Album selection and output

- Read all pages in the artist's Albums category.
- Exclude singles, compilations and guest-only releases.
- Remove duplicate Spotify album IDs. Keep distinct editions.
- Use the original album name as alternative text. Preserve prefixes, spacing
  and punctuation. Do not add visible captions or rewrite episode numbers.
- The creator checks each album's metadata and selects from the cover URLs
  already recorded in the JSON file. It does not download images.
- By default, require covers at least 300 by 300 pixels. Set
  `--min-cover-width` and `--min-cover-height` independently; an omitted
  dimension remains 300. For each album, choose the smallest image by pixel
  area that meets both minimums. If none qualifies, choose the largest image
  below the minimums. Equal-sized candidates retain Spotify's response order.
  If Spotify omits dimensions, consider those candidates after dimensioned
  candidates in Spotify's response order.
- If no usable cover URL can be selected from the JSON file, apply
  `--if-missing-cover`.
  `text` shows the unchanged album name as a linked button without an icon.
  `skip` and `text` report warnings, not failed-check exit codes for covers.
  `error` returns code 1 and preserves any existing output.
  Other metadata and market checks still apply in every mode.
- With `--market`, use the market-filtered artist album endpoint. Exclude albums
  whose returned market list does not contain the selected country, or whose
  returned restrictions block availability. If market fields are absent,
  rely on the endpoint's market filter. Do not request track lists.
  Album availability means at least one track is available, not all tracks.
  This is not a playback guarantee. Market does not select language.
- Use the selected template as the layout and card-style blueprint on every
  run. In its single grid, the first Spotify album picture card is the
  blueprint: the app replaces the grid's album picture-card group with one
  generated card per selected album, while retaining non-album cards and the
  rest of the dashboard layout.
- For each generated picture card, copy the blueprint's settings and replace
  `image.media_content_id` with that album's usable cover URL,
  `tap_action.url_path` with `https://open.spotify.com/album/ID` for that
  album's Spotify ID, and `alt_text` with its unchanged album name. For
  example, the blueprint's `columns: 6` grid option and image metadata are
  copied, while those three values come from the current album. Other album
  picture cards in the template are not reused as separate blueprints.
- If `--if-missing-cover text` applies, generate a linked text button instead
  of a picture card. It uses the unchanged album name and generated Spotify
  link, and retains the blueprint's tap-action settings and `grid_options` if
  present; image settings are not copied to the button. `skip` omits that
  album, while `error` stops without publishing.
- Keep layout and card-style changes in the template; do not change the
  template or use edits in the existing output as the next run's template.
- Write only albums that pass the required checks and selected cover policy.
  A complete run can write an empty
  album-card list. Do not keep stale cards as a fallback.
- Preserve the existing output if album retrieval is incomplete or
  authentication fails. Do not write a partial catalogue.

Date sorting uses January 1 for a year-only date and the first day for a
month-only date. Title sorting uses case-sensitive Unicode text order.
It does not use numeric episode order or locale rules.

## Spotify requests and rate limits

Only `spotify-getter` makes network requests. The creator reads the collection
file and writes YAML offline.

The getter sends requests one after another. Each request has a 20-second
timeout, and redirects are not followed. The timeout does not limit the whole
run.

The getter sleeps for `--min-delay` before it checks the rolling-window budget.
It records the request time after all local waits.

On HTTP 429, read Spotify's `Retry-After` header, wait that many seconds and
retry the same request. Repeated 429 responses have no retry cap.
Use Ctrl+C to stop the run. Missing, invalid or unsupported wait times cause an
explicit error. Other HTTP errors are not retried.
The retry also obeys the local budget and minimum delay.

The budget applies to one run. It does not include other processes that use
the same credentials. The default of 6 is an app safeguard, not a guaranteed
Spotify allowance. It does not reset an exhausted quota.
See [Spotify rate limits](https://developer.spotify.com/documentation/web-api/concepts/rate-limits)
and [quota modes](https://developer.spotify.com/documentation/web-api/concepts/quota-modes).

## Logs

| Level | Content |
| --- | --- |
| `TRACE` | Redacted API JSON, per-request delays and album checks |
| `DEBUG` | Authentication mode, safe request parameters, page counts and retries |
| `INFO` | Run settings, local waits, request endpoints, HTTP status and elapsed time |
| `SUCCESS` | Output written and album counts |
| `WARNING` | Omitted albums and HTTP 429 waits |
| `ERROR` | Request failures |
| `CRITICAL` | A tool stopped without publishing its output |

With neither destination enabled, normal output is silent.
With both destinations enabled, stdout and the file contain the same logs.
Each run closes its log file.

At TRACE, JSON bodies from token and album responses are logged before
HTTP error handling. Sensitive fields and known credential values are redacted,
including values in error messages. Non-JSON bodies are marked as omitted.
Headers, raw non-JSON bodies and exception local variables are not logged.
The creator's logs describe offline selection and output.

```text
uv run spotify-getter ARTIST_URL --output ALBUMS.json --verbose --log-dir spotify-reports --log-level TRACE
uv run ha-dashboard-creator ALBUMS.json --output DASHBOARD.yaml --verbose --log-dir creator-reports --sort title
```

Each tool writes its own log. The creator includes its run summary at every
selected level; the getter logs collection counts. Log-open failures stop that
tool before output publication. The getter preserves an existing JSON file if
collection fails; the creator preserves an existing dashboard if validation
or rendering fails.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | The tool completed successfully, or help/version was shown. |
| `1` | Runtime validation, authentication, retrieval, template, output or logging failed. |
| `2` | Argument parsing failed: a required argument is missing, an option is unknown, or a choice or numeric range is invalid. |

Invalid artist URLs, market codes and authentication inputs return code 1
during getter validation. Creator warnings under `skip` or `text` permit code
0; `error` stops publication with code 1.

## Install outside the repository

Build a wheel (an installable Python package) from the repository root:

```text
uv build --wheel
```

Install the wheel:

```text
uv tool install dist/spotify_dashboards-0.2.0-py3-none-any.whl
```

On Windows, use `dist\spotify_dashboards-0.2.0-py3-none-any.whl`.
If you install from another directory, use the full path to the wheel.
After installation, run `spotify-getter` and `ha-dashboard-creator` without
`uv run` from any directory.
The default template is included in the package. No repository files are
needed. Use `--template PATH` to select your own template. To start a custom
layout, copy the packaged
[template](src/spotify_dashboards/HA_template_die-drei-Fragezeichen.yaml)
and edit the copy.

## Budgeted live acceptance

The developer command `scripts/live_acceptance.py` checks a wheel-installed app
outside the source tree. It is separate from the app CLI. Ordinary tests and
CI use controlled HTTP and make no live requests. Live acceptance is still
pending; the offline harness tests are not live evidence.

Before a live run:

1. Get permission to use the developer app's Spotify quota.
2. Set one authentication mode in the current environment as in the
   quickstart. The harness has no credential arguments. Do not copy secrets
   into commands or evidence files.
3. Choose a positive total API-attempt cap. There is no default.
   Count one token request for developer credentials, every album page and
   every retry. A supplied token needs no token request.
4. Choose output and a **new** evidence directory outside the source tree.
   Keep both private until you review the result. The harness rejects evidence
   directories in this repository.
5. Add `--allow-live` only when you consent to the requests. Building and
   installing alone does not run Spotify acceptance.

For example, build and install into a separate environment in PowerShell:

```powershell
uv build --wheel
$work = Join-Path $env:TEMP "spotify-acceptance"
uv venv "$work\venv"
uv pip install --python "$work\venv\Scripts\python.exe" .\dist\spotify_dashboards-0.2.0-py3-none-any.whl
$evidence = Join-Path $work ("run-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
```

After you approve a cap of 6 API attempts, run:

```powershell
& "$work\venv\Scripts\python.exe" -I .\scripts\live_acceptance.py https://open.spotify.com/artist/0vLsqW05dyLvjuKKftAEGA --allow-live --max-attempts 6 --output "$work\dashboard.yaml" --evidence $evidence --sort title --market DE
```

On Linux or macOS, use:

```sh
uv build --wheel
work="$(mktemp -d)"
uv venv "$work/venv"
uv pip install --python "$work/venv/bin/python" dist/spotify_dashboards-0.2.0-py3-none-any.whl
"$work/venv/bin/python" -I scripts/live_acceptance.py https://open.spotify.com/artist/0vLsqW05dyLvjuKKftAEGA --allow-live --max-attempts 6 --output "$work/dashboard.yaml" --evidence "$work/evidence" --sort title --market DE
```

The script remains in the repository; the installed package and temporary run
directory must be outside it. Use the installed Python with `-I`, not
`uv run python`, which selects the source package. Use each tool's `--help`
for its options.
The harness uses the packaged template and default cover policy. It accepts
`--market`, `--sort`, `--album-limit`, `--rate-limit` and `--min-delay`, with
the app's values and defaults. Like the tools, it refuses an existing
`--output` before it creates evidence or makes requests. Add `-f` to overwrite
the output.

The transport counts attempts before sending them. It stops before an attempt
would exceed the cap, even during repeated 429s. A 429 at the cap stops
immediately instead of waiting for a retry that cannot run. Within the budget,
the app still applies its minimum delay, rolling limit and `Retry-After`.
This is an attempt cap, not a time limit. Spotify can request a long wait.
Use Ctrl+C to stop; interrupted acceptance is incomplete.
The normal app's unlimited 429 retry policy is unchanged.

The harness stages the dashboard in a temporary directory. It publishes only
after a complete successful run and a credential-value check. Incomplete
retrieval, exhausted budget, rejected authentication, HTTP failures and quota
blocks preserve the existing output or leave a new output absent. Code 0
means the complete catalogue and dashboard checks succeeded. Code 1 means
incomplete acceptance or a file error; code 2 means invalid harness arguments
or an invalid installation. Missing credentials remain pending, not successful.

Read `result.json` in the selected evidence directory. It records the UTC
capture time, cap, attempt count, quota and budget outcomes, completed checks,
safe request parameters, HTTP statuses, JSON bodies and diagnostics. With a
supplied token, `token_endpoint_succeeded` remains false because that endpoint
was not used; successful album access checks the token. An HTTP 200 on an
album page alone does not prove complete retrieval.

Evidence uses the app's recursive redaction for credentials, sensitive fields
and echoed secret values. It includes no authentication headers or raw
non-JSON bodies. Public response data stays unchanged. `Retry-After` is the
only retained response header. Evidence from an actual run is labelled `live`;
temporary evidence in offline tests uses substituted responses and is not
claimed as live acceptance. Review redaction manually before sharing.
To prepare fixtures, follow the
[safe fixture procedure](#offline-spotify-response-fixtures). Keep the capture
date, source and any test-only changes. Do not promote incomplete acceptance
to a complete live catalogue result.

The temporary run directory is removed automatically. Keep only the reviewed
dashboard and evidence you need. Remove each named evidence directory and
the separate virtual environment when finished. Do not remove the repository
or a shared temporary-directory root. If evidence cannot be saved after
publication, the harness returns code 1 and warns that output may exist.

## Development and edit rules

Read [AGENTS.md](AGENTS.md) before edits. Use the
[review standards](docs/agents/review-standards.md) for Google Python style,
portable APIs and dependencies, STE-style text and cross-file consistency.
The standards separate manual review from the automated checks below.

```text
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy
uv run python scripts/check_lf.py
uv run python scripts/check_imports.py
uv run python scripts/check_doc_links.py
uv run pytest -q -p no:cacheprovider
```

Ruff checks syntax, selected lint rules, import order and Google-style
docstrings. The format check checks layout. Tests check CLI behavior with
mock API responses and real temporary files. The installed CLI test builds a
wheel and installs it in a clean temporary environment. It creates a dashboard
outside the repository with controlled HTTP responses. Real connections are
blocked. It uses runtime dependencies from the local uv cache after locked
sync. Review portability and English manually as well. CI runs these checks on
Linux, macOS and Windows.
Local WSL tests do not prove the other OS results.

### Local documentation links

Run `uv run python scripts/check_doc_links.py` from the repository root.
On Windows, use `uv run python scripts\check_doc_links.py`.
CI runs the same offline check on Linux, macOS and Windows.
The development-only `markdown-it-py` parser reads rendered Markdown links,
including images, reference links and links in tables.

The check reads tracked `.md` files from the working tree.
Stage new documentation before checking it. Deleted sources and
symlink sources are skipped. Existing untracked destinations can satisfy a
local check; commit required destinations so CI can also find them.
Relative destinations start at the source file's directory. A leading `/`
starts at the repository root. Files and directories must exist inside the
repository. Links through symlinks to external paths fail without reading
those targets. Percent-encoded paths and fragments are decoded.
Query strings do not change the local destination.

For Markdown targets, fragments must match a heading ID. IDs use lowercase
heading text, including inline code and image alternative text. Spaces become
hyphens; letters, numbers, combining marks, hyphens and underscores remain.
Other punctuation and symbols are removed. Repeated IDs receive the first
unused `-1`, `-2` or later suffix. ATX headings (`# Title`) and Setext headings
(underlined titles) are supported. Fragment matching is case-sensitive.

External URLs are skipped without requests. Code examples, raw HTML links and
custom HTML anchors are outside this check's scope. Fragments on non-Markdown
targets are not checked. An unresolved reference label renders as plain text,
so it is not checked as a link.

Broken links return code 1 with the source path, Markdown block's starting
line and error category. The check omits destination values and document
contents from diagnostics. Git, decoding and file-read errors return code 2.
Success returns code 0. The check changes no files or index entries.
Tests run the command in temporary Git repositories with network access
blocked.

### Type checking

Run `uv run mypy` from the repository root. CI uses the same command on all
three operating systems. A type error makes this command fail.

We compared [mypy](https://mypy.readthedocs.io/en/stable/),
[Pyright](https://github.com/microsoft/pyright) and
[ty](https://docs.astral.sh/ty/). These tools support Python 3.14.
Mypy 2.4.1 runs on the project's Python version and provides strict checks
with mature library stubs. Pyright adds a Node runtime. ty works well with uv,
but uses different controls for strict checks. We selected mypy.

The configuration checks every application module under `src` and maintenance
scripts under `scripts` in strict mode.
It rejects untyped functions, missing library stubs and unused ignores.
JSON and YAML enter the app as `object`. Container guards check their shapes;
field checks then establish the required types. These guards do not assume
that all data from Spotify or a template is valid.

HTTPX and Loguru supply their own types. The development tools include
`types-PyYAML`, `types-pycountry`, and `types-jsonschema`. The pycountry stub release has a different
version from the runtime package; it covers the country lookup used here.
No application module is excluded. No missing imports are ignored.

Tests are not in the strict type-checking scope. Pytest and HTTP fixtures
remain checked by Ruff and the test suite. A regression test runs the checker
with this configuration against a controlled invalid assignment. It requires
an error exit code and the expected diagnostic.

### LF line endings

Run `uv run python scripts/check_lf.py` from the repository root.
On Windows, use `uv run python scripts\check_lf.py`.
CI uses this check on Linux, macOS and Windows.

The check reads tracked regular files in the working tree, not normalized
index content. It rejects CRLF and lone CR. It reports file names only and
does not rewrite or stage files. An invalid file returns code 1.
A Git or file-read error returns code 2.

Git attributes control text and binary classification. Explicit `-text`
and `binary` files are skipped. Explicit text files are checked.
For automatic or unspecified text attributes, Git's binary diff detection
identifies binary content. This also lets the check detect text with lone CR,
which Git's line-ending conversion can otherwise classify as binary.

The scope excludes untracked files, Git internals, symlinks, submodules,
virtual environments (`.venv`, `venv`), Python caches and `.env` files.
Deleted working-tree files are skipped. An external path is not read.
Track new repository files before running the check.

Keep `.gitattributes` and `.editorconfig` active. To fix a reported text file:

1. Review the file and confirm that it is text.
2. Select LF in the editor's line-ending control, then save that file.
3. Run the LF check again.
4. Review `git diff -- PATH` and stage only the intended file.

Do not apply text conversion to binary files. `git add --renormalize` alone
does not fix an editor-written working-tree violation; it changes the index.

### Module imports and timing tests

Run `uv run python scripts/check_imports.py` to check Python imports in
`src`, `tests` and `scripts`. On Windows, use
`uv run python scripts\check_imports.py`. CI runs the same check.
It returns code 1 for a symbol-import violation and code 2 for a read or
syntax error. You can pass file or directory paths to check a smaller scope.

Use module imports, such as `import pathlib` or `from urllib import parse`
(`parse` is a module). The check resolves module paths without importing
their code. The approved symbol imports are:

- Types from `typing` and `collections.abc`.
- `annotations` from `__future__`.
- The shared `logger` from Loguru.
- Loguru `Record` inside an `if TYPE_CHECKING` or `if typing.TYPE_CHECKING`
  block.
- Module imports from `spotify_dashboards` (not symbol imports).

Star imports are not permitted. Type checks and Ruff remain active alongside
this structural check.

Request timing tests replace only the Spotify module's private `_monotonic`
and `_sleep` callables. Production uses portable `time.monotonic` and
`time.sleep`. Shared standard-library functions are not patched.
Tests observe HTTP attempts and waits through the public CLI. They check
minimum delays, repeated retries and the exact rolling-window budget without
real sleeps.

### Offline Spotify response fixtures

Run `uv run pytest -q -p no:cacheprovider tests/test_response_fixtures.py`
to replay the fixtures. On Windows, use
`tests\test_response_fixtures.py`. The ordinary test suite and all three CI
jobs include these tests. No live request or Spotify credential is needed.

The JSON files in `tests/fixtures/spotify` separate provenance (where data
came from) from the response body:

| Fixture | Evidence and scope |
| --- | --- |
| `captured-token.json` | Captured token success on 2026-11-06. The token is replaced with `[REDACTED]`. |
| `captured-albums.json` | Complete captured first page, page size 1 and total 128, from the same run. Optional market fields are absent. This is not a complete catalogue capture. |
| `captured-quota.json` | Captured HTTP 429 body from that run. No response headers are retained. The missing-header replay is a test condition, not evidence that the live `Retry-After` header was absent. |
| `synthetic-pages.json` | Invented complete pages with optional market fields, market exclusions and missing-cover text fallback. |
| `synthetic-errors.json` | Invented token HTTP 400 and album HTTP 400, 401, 403, 429 and 500 responses. The 429 retry header and recovery page are also invented. |

Each fixture records its kind, source, date and changes. The captured files
come from the existing redacted run log dated 2026-11-06 at 21:45:25 UTC.
No safe capture of the remaining catalogue, a market-filtered success,
the other error responses or the 429 headers is available in this set.
Synthetic data fills these test gaps. It does not explain the earlier
HTTP 400 failure or prove live acceptance.

Tests replay responses through the real CLI with strict HTTP mocks.
Unexpected requests fail. Tests check exact dashboard content, error exit
codes, preserved output, market selection without track calls and useful
TRACE JSON. Fake waits keep retries offline and fast.
Tests insert known secret sentinels in memory, not in saved fixtures.
They require redaction in stdout and saved logs. All higher log levels must
omit response bodies.

To add a fixture without making a live request:

1. Use an existing response you are allowed to use, or create synthetic data.
2. Before you save captured data in this repository, remove credentials,
   tokens, authentication headers and private strings, including echoed
   copies in error text. Replace required token values with `[REDACTED]`.
   Do not copy raw logs, request headers or transport dumps into fixtures.
3. Set `provenance.kind` to `captured` or `synthetic`. Record the source,
   date (or unknown), removed fields and any test-only changes. Do not label
   invented pages, fields or headers as captured.
4. Add a CLI replay with controlled HTTP. Use temporary output files.
   Extend the fixture inventory and provenance assertions in the tests.
5. Run the fixture tests and review the diff before staging specific files.
   The placeholder check is a guard, not a general secret detector.

Full live Spotify acceptance and the first dashboard remain unverified.
See [the glossary](GLOSSARY.md) for terms and
[the current requirements](docs/requirements.md) for the behavior contract and
evidence limits.
