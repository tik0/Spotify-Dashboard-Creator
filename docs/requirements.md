# Current application requirements

This is the authoritative behavior reference for version `0.2.0`, reconciled
on 2026-11-10. It records the approved decisions and current tool contracts.
Use it to implement changes and review behavior. Use the
[README](../README.md) for setup and commands and the
[glossary](../GLOSSARY.md) for domain terms.

Requirements describe intended behavior. The [evidence section](#acceptance-evidence)
states what has been verified. A test with controlled HTTP responses is not
live Spotify acceptance.

When a new request conflicts with this reference, surface the conflict before
changing behavior. Update this reference and the README with approved changes.

## Tool contracts

The install provides two independent commands:

- `spotify-getter` collects one complete artist Albums-category listing and
  publishes a JSON collection. This is the only command that calls Spotify.
- `ha-dashboard-creator` reads and validates that JSON file, then publishes
  Home Assistant dashboard YAML offline. Dashboard settings can be changed
  and retried without recollecting Spotify data.

Both tools require Python 3.14 or later and are distributed in the same
installable package. The package includes the default dashboard template and
JSON Schema.

### Spotify getter

| Argument | Accepted values and default | Required behavior |
| --- | --- | --- |
| `ARTIST_URL` | Required HTTPS URL on `open.spotify.com` | Select an artist with a 22-character alphanumeric Spotify ID. Accept locale prefixes such as `intl-de`. Reject other resource kinds, credentials in the URL and ports other than 443. |
| `--output PATH` | Required path | Create a collection JSON file. Refuse an existing output before other run actions unless `-f` is set. |
| `-f` | Flag; default: off | Overwrite existing output without reading or comparing it. Failed retrieval preserves existing output. |
| `--market CODE` | Assigned ISO 3166-1 alpha-2 code; default: none | Normalize case and request that market's album listing. |
| `--album-limit N` | Integer 1–50; default: 50 | Set page size, not a total limit. Read all pages. |
| `--rate-limit N` | Positive integer; default: 6 | Limit Spotify API attempts to N per rolling 30 seconds in this run. |
| `--min-delay MS` | Non-negative integer; default: 10 | Sleep before every API attempt. Zero disables only this extra delay. |
| `--client-id ID` | Default: `SPOTIFY_CLIENT_ID` | Select developer authentication. An explicit ID requires an explicit secret. |
| `--client-secret SECRET` | Default: `SPOTIFY_CLIENT_SECRET` | Select developer authentication. An explicit secret requires an explicit ID. |
| `--access-token TOKEN` | Default: `SPOTIFY_ACCESS_TOKEN` | Use an existing app-only token instead of developer authentication. |
| `--ignore-certificate-errors` | Flag; default: off | Disable server certificate and hostname verification for token and album requests in this run. Warn on stderr even when logs are off. |
| `--verbose` | Flag; default: off | Enable stdout logs. |
| `--log-dir DIR` | Default: none | Create the directory if needed. Save logs in one timestamped `.log` file. |
| `--log-level LEVEL` | `TRACE`, `DEBUG`, `INFO`, `SUCCESS`, `WARNING`, `ERROR`, `CRITICAL`; default: `INFO` | Normalize case and filter ordinary logs. This option alone enables no destination. |
| `-h`, `--help` | Flag | Show help and exit with code 0, without requests. |
| `--version` | Flag | Print `spotify-getter 0.2.0` and exit with code 0, without requests. |

### Data-contract file

The packaged
[JSON Schema](../src/spotify_dashboards/spotify-albums.schema.json) is the
shared interface for creator tools. Contract version 1 contains:

- `contract_version`: integer `1`.
- `source`: provider (`spotify`), artist ID, normalized market or `null`,
  collection timestamp, requested page size and total number of album entries.
- `albums`: the complete JSON objects returned in Spotify's album `items`
  arrays, preserving API order and duplicate entries. The getter does not
  normalize, sort or discard album fields.

The getter validates the completed collection against this schema before
publication. The creator validates the file before reading any album fields.
Album items remain open JSON objects so the complete Spotify bodies are
preserved. Future contract-shape changes require a schema/version update;
creators must reject unsupported versions rather than guess.

### Home Assistant dashboard creator

| Argument | Accepted values and default | Required behavior |
| --- | --- | --- |
| `ALBUMS_JSON` | Required file path | Read a version-1 collection that conforms to the packaged JSON Schema. |
| `--output PATH` | Required path | Create this dashboard. Refuse an existing output before other run actions unless `-f` is set. Reject template output paths even with `-f`. |
| `-f` | Flag; default: off | Overwrite existing output without reading or comparing it. Failed creation preserves existing output. |
| `--template PATH` | Default: packaged `HA_template_die-drei-Fragezeichen.yaml` | Select the YAML layout and album-card blueprint. |
| `--if-missing-cover MODE` | `skip`, `text`, `error`; default: `text` | Omit the card, use a linked text button, or stop without publication when no valid cover URL is in the JSON file. |
| `--min-cover-width PIXELS` | Positive integer; default: 300 | Prefer a recorded image at least this many pixels wide. |
| `--min-cover-height PIXELS` | Positive integer; default: 300 | Prefer a recorded image at least this many pixels high. |
| `--sort MODE` | `date`, `title`; default: `date` | Sort descending. Break ties by Spotify album ID ascending. |
| `-r` | Flag; default: off | Reverse the selected sort to ascending. Keep equal values ordered by Spotify album ID ascending. |
| `--verbose` | Flag; default: off | Enable stdout logs. |
| `--log-dir DIR` | Default: none | Create the directory if needed. Save logs in one timestamped `.log` file. |
| `--log-level LEVEL` | `TRACE`, `DEBUG`, `INFO`, `SUCCESS`, `WARNING`, `ERROR`, `CRITICAL`; default: `INFO` | Normalize case and filter ordinary logs. This option alone enables no destination. |
| `-h`, `--help` | Flag | Show help and exit with code 0. |
| `--version` | Flag | Print `ha-dashboard-creator 0.2.0` and exit with code 0. |

The creator selects images locally from recorded URLs and dimensions; it makes
no network requests and cannot establish whether a URL remains live.

After argument parsing, both commands check the output path before input
validation, authentication, requests, template reads or log creation.
Without `-f`, any existing output path returns code 1 with overwrite guidance.
This includes directories and dangling symlinks. Help, version and argument
parsing retain their normal behavior. With `-f`, generate fresh output without
reading, comparing, merging or adapting existing output. Keep atomic
publication and no-clobber protection against files created during the run
when `-f` is absent.

### Input errors and exit codes

| Code | Contract |
| --- | --- |
| `0` | A tool completed successfully, or help or version was shown. Creator omissions and `skip`/`text` cover warnings are allowed. |
| `1` | Runtime validation, authentication, retrieval, JSON Schema, template, output or logging failed. |
| `2` | Argument parsing failed: required argument missing, unknown option, invalid choice, or invalid numeric range. |

Invalid artist URLs, market codes and authentication are getter validation
errors (code 1), before requests. The creator validates its JSON, template and
output paths locally before publishing.

Required errors go to stderr even when logs are disabled or filtered.
Album omissions and cover warnings also go to stderr.
With `skip` and `text`, cover warnings allow
publication with code 0; `error` stops publication with code 1.

## Authentication

- Support developer Client ID and Client Secret through Spotify Client
  Credentials, or an existing app-only access token.
- Explicit authentication overrides all authentication environment settings.
  An explicit token cannot be combined with either explicit developer option.
  An explicit developer pair must be complete; environment values cannot
  complete it. Reject an empty explicit token or empty member of that pair.
- Without explicit options, select either `SPOTIFY_ACCESS_TOKEN` or the complete
  `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET` pair. Trim environment values.
  Reject mixed modes, incomplete pairs and missing authentication.
- A supplied token bypasses the token endpoint. Developer authentication obtains
  one token for the run. Do not fall back to another authentication mode when
  a token is rejected. HTTP 401 and 403 are fatal authentication failures.
- Account passwords, user-login OAuth and account-country workarounds are
  outside the supported contract. Public album data needs no playlist scope.
  Spotify app-mode, account eligibility and quota rules still apply. Supported
  input is not proof that Spotify will permit a particular live request.
- Keep credentials out of diagnostics and generated output. Prefer environment
  variables: explicit secrets can appear in shell history and process lists.

## Catalogue and ordering

- Retrieve all pages from the artist album endpoint with `include_groups=album`.
  Include unnumbered albums and specials in that category. Exclude singles,
  compilations and guest-only releases. Do not infer episode membership.
- Preserve the selected market and requested page size across pagination.
  Require a valid item list, non-negative integer total and explicit next-page
  field. Reject unsafe, unexpected or repeated pagination URLs, changing totals
  and a final item count that differs from the total. These failures stop
  publication, even after earlier pages succeeded.
- Validate album ID, nonblank original name and release date. Accept year,
  month and day precision. Reject a returned non-album type; a missing type
  does not override the endpoint's category filter.
- Omit invalid metadata with a reason. Deduplicate valid records by Spotify
  album ID, keeping the first accepted record. Keep distinct album editions.
- Preserve original names, including prefixes, spacing and punctuation.
  Use the unchanged name as picture alternative text or text-button content.
  Add no visible picture caption. Do not parse, pad or rewrite episode numbers.
- For `date`, sort newest first. Use January 1 for a year-only date and the
  first day for a month-only date. For `title`, use case-sensitive Unicode text
  order, descending, not numeric or locale order. In both modes, equal values
  use album ID ascending. With `-r`, reverse the selected date or title sort
  to ascending; keep album ID ascending for ties. This also applies when
  `--sort` is omitted and defaults to `date`.

## Album-level market availability

Without `--market`, request the unfiltered catalogue and make no country check.
Inclusion is not evidence of worldwide playability.

With `--market`, send the country to the artist album endpoint. Exclude an
album if its returned `available_markets` list lacks that country, or if its
returned `restrictions` mapping has a truthy `reason`. If these optional fields
are absent, rely on the endpoint's market filter.

Check album availability only. Make no track-list requests. An available album
can contain unavailable tracks; at least one available track is sufficient.
This is not a playback guarantee and does not select audio language.

## Covers, templates and safe output

- The getter preserves the image candidates in each complete Spotify album
  object. The creator considers HTTPS cover URLs on `i.scdn.co` with a path.
- Prefer the smallest candidate by pixel area that meets both configured
  minimum dimensions (300x300 by default). If no candidate meets both, choose
  the largest dimensioned candidate below the minimums. Preserve Spotify's
  response order for equal areas. Candidates without valid dimensions are
  considered after dimensioned candidates, in response order.
- The creator is offline and does not check whether a cover URL still works or
  download/verify its image contents. Cover selection depends only on the
  checked URL shape and dimensions captured in the JSON file.
- If no cover URL can be selected, apply `--if-missing-cover`:
  `skip` warns and omits the card; `text` warns and uses a button with the
  unchanged name, no icon and the album link; `error` stops without publication.
  Metadata and market rules still apply.
- Require exactly one grid section containing Spotify album picture cards in
  the template. Use its first album picture card as the blueprint. Replace the
  album picture-card group with generated cards; do not reuse the other album
  picture cards as separate blueprints. For each picture card, copy the
  blueprint and replace `image.media_content_id` with the album's usable cover
  URL, `tap_action.url_path` with its Spotify album URL, and `alt_text` with
  its unchanged album name. Preserve the blueprint's other settings, as well
  as non-album cards and the rest of the layout. Text buttons use the album
  name and link, and retain tap-action settings and any grid options, not
  image settings.
- Generate album links as `https://open.spotify.com/album/ID`. Keep the template
  unchanged. YAML formatting and comments need not survive serialization.
- Render from the selected template, not layout edits in the existing output.
  The creator does not read or compare against an existing dashboard.
- The getter publishes JSON only after complete catalogue retrieval. The
  creator publishes YAML only after contract, album metadata and template
  validation and successful rendering. A complete collection may produce an
  empty album-card list. Do not publish partial catalogue data or keep stale
  cards as a fallback.
- Write UTF-8 YAML with LF through a temporary file in the output directory.
  Create missing parent directories. With `-f`, replace output atomically;
  for a new file, avoid overwriting a file created before publication.
  Retrieval and authentication errors preserve an existing collection file.
  Contract, template and pre-publication errors preserve an existing dashboard
  or leave a new output absent. Report write failures.
- The app writes a file only. It does not install a dashboard in Home Assistant.

## Request timing and failures

Use HTTPX environment proxy handling on Windows, Linux and macOS.
Honor `HTTPS_PROXY`, fallback `ALL_PROXY`, and bypass rules in `NO_PROXY`,
including lowercase forms. `HTTP_PROXY` applies to HTTP destinations, not
Spotify's HTTPS endpoints. Apply these settings to authentication and every
album page. Support HTTPX Basic proxy authentication in proxy URLs.
Keep TLS verification enabled by default and honor `SSL_CERT_FILE` and
`SSL_CERT_DIR`. With explicit `--ignore-certificate-errors`, disable server
certificate and hostname verification for token and album requests, including
HTTPS tunnels through HTTP proxies. Ignore CA environment settings for these
connections. Emit a warning about credential and data interception on stderr
and at WARNING log level. Do not bypass proxy authentication or other failures.
Do not evaluate PAC files, including `WSL_PAC_URL`, or add automatic NTLM,
Kerberos or custom operating-system proxy discovery. Explicit environment
settings are the portable configuration contract.

Report invalid proxy configuration and proxy tunnel failures explicitly.
Separate TLS context setup from HTTP client setup. For setup failures, report
the category, a fixed safe reason, exception type and configured environment
variable names without values. Keep unknown causes labelled as HTTP client
configuration failures. State that no HTTP request was sent and Spotify
credentials were not checked. Do not copy raw setup exception text.
Distinguish proxy authentication rejection (HTTP 407) from other tunnel
failures. Never include proxy URLs, credentials, authorization headers or raw
proxy exception messages in diagnostics. Preserve existing output on failure.
Do not silently bypass a failed proxy or retry the request directly.

Use sequential requests with a 20-second HTTP client timeout and redirects
disabled. The timeout does not bound the full run.

Only the getter makes network requests. Before every Spotify API attempt,
sleep for `--min-delay`, then wait for a slot in the rolling 30-second budget.
Record the attempt time after local waits. Expire timestamps that are at least
30 seconds old. Token, album, retry and failed HTTP attempts share one budget.

For HTTP 429, read `Retry-After` as ASCII integer seconds, including zero.
Wait, then retry the identical request with the normal local timing rules.
Repeated 429 responses have no retry cap. Ctrl+C can stop the run.
Missing, invalid or unsupported durations, or failed waits, cause explicit
errors. Other HTTP and transport failures are not retried.

For an artist-albums HTTP 400 response with the exact error message
`Invalid limit`, report the rejected page size and recommend a smaller
`--album-limit`, for example `1`. Do not infer the maximum accepted value,
retry automatically or change page size. Preserve existing output, including
when an earlier page succeeded. Other HTTP 400 responses retain the ordinary
safe error message; do not copy arbitrary response text into required errors.

This per-run safeguard neither accounts for other processes nor guarantees a
Spotify allowance. It does not reset an exhausted quota.

### Opt-in developer acceptance

The separate [acceptance command](../scripts/live_acceptance.py) runs the
installed package in a temporary directory outside the source tree. It requires
explicit `--allow-live` consent and a positive `--max-attempts` with no default.
Credentials come only from the developer's environment. Ordinary tests and
CI substitute HTTP responses and make no live requests.

Count token, album-page and retry attempts before transport. Stop before
exceeding the total cap. Keep the app's local timing and retry behavior within
that cap. A 429 at the cap stops without another wait. This does not change
the normal app's retry policy or impose a wall-clock limit.

Apply the tools' output rule. Without `-f`, refuse an existing `--output`
before you create the evidence directory or make a request. Without `-f`, do
not overwrite a file that appears during the run. With `-f`, replace the
output without reading or comparing it. Stage dashboard output until the app
completes successfully. A budget stop, quota block, failed request or partial
retrieval is incomplete acceptance and preserves existing output. Record
redacted JSON evidence, capture time, request counts, statuses and completed
checks in a new directory outside the source tree. Preserve public data; retain
only the `Retry-After` response header.
Reject publication if the dashboard contains credential values.
Evidence-write failure can occur after publication and must return an error.
See the [command and cleanup guide](../README.md#budgeted-live-acceptance).

## Plain-text logs

- Each command has its own logging options and emits a separate timestamped
  UTF-8 `.log` file when `--log-dir` is set. With no destination, normal
  stdout is silent. Close each log file per run.
- The creator includes a `RUN SUMMARY` at every selected severity, including
  counts and written and omitted albums. Do not compare existing output.
  Failed creator runs include a failure summary. An early output-exists
  rejection creates no log or summary file. The
  getter logs collection counts and errors but does not produce a dashboard
  comparison.
- Ordinary records include UTC time and severity. TRACE includes redacted
  response JSON, delays and album checks in the getter. DEBUG adds
  authentication mode, safe query parameters, page counts and retries. INFO
  includes run settings, waits, endpoints, status and elapsed time. SUCCESS
  marks publication. WARNING marks omissions and 429 waits. ERROR marks
  request failures; CRITICAL marks an aborted run.
- Log token and album response JSON at TRACE before HTTP error handling.
  Recursively redact sensitive fields and known credential strings, including
  echoed copies. Higher levels omit response bodies. Omit raw non-JSON bodies,
  headers and exception local variables. TRACE still contains public metadata;
  redaction tests are not a guarantee against every possible private value.
- Required stderr errors bypass severity filtering. A log-open failure stops
  that command's requests and publication. A later log-write failure returns
  code 1 and can occur after output was published.

## Acceptance evidence

As of 2026-11-10, the suite has offline tests in WSL
Ubuntu-26.04, with strict mypy, Ruff lint/format, import and LF checks.
See the [development commands](../README.md#development-and-edit-rules).

- [CLI tests](../tests/test_cli.py) check collection and creation through
  controlled HTTP responses and temporary files.
- Contract tests verify the checked-in JSON Schema, raw album-body
  preservation, and creator operation without network requests.
- [Installed-package tests](../tests/test_installed_cli.py) build a wheel,
  install it in a clean environment and run both commands outside the source
  tree with default and custom templates. They also run the acceptance harness
  through the installed app. Real connections are blocked.
- [Acceptance harness tests](../tests/test_live_acceptance.py) check opt-in
  gates, exact attempt caps, timing, partial retrieval, failures, redaction
  and safe publication with controlled transport responses and blocked sockets.
- [Fixture tests](../tests/test_response_fixtures.py) replay captured and
  synthetic bodies offline. The
  [fixture inventory](../README.md#offline-spotify-response-fixtures) records
  provenance and test-only conditions. Captures contain token success, only
  the first album page (one item, total 128), and a quota-error body.
  They contain neither a complete catalogue nor captured 429 headers.

Full live Spotify acceptance and the initial requested dashboard remain
unverified. A complete 128-album capture and market-filtered success capture
are missing. Synthetic errors are not live evidence.
No live requests are authorized by this document. The
[acceptance command](../scripts/live_acceptance.py) provides a tested opt-in
harness. Actual live acceptance remains pending.

CI is configured for Linux, macOS and Windows. Local WSL results do not prove
native macOS or Windows results, nor do offline tests prove Home Assistant
playback or current Spotify eligibility and quota.
